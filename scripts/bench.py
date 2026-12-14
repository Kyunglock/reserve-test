#!/usr/bin/env python3
"""수강신청 벤치마크 실행기.

실행 1회 = DB 초기화 → 비교 대상 전환(캐시 비움) → 지표 스냅샷 → k6 부하 → 지표 스냅샷 → 정합성 검증 → CSV 1행.

- 비교 대상(동시성 방식, 트래픽 처리 방식)은 WAS 를 재기동하지 않고 /admin/config 로 전환한다.
  모든 방식이 같은 JVM, 같은 커넥션 풀, 같은 DB 에서 실행된다.
- 반복(rep)을 가장 바깥 루프로 두어 시간에 따른 환경 변화가 모든 비교 대상에 고르게 섞이도록 한다.
- 이미 CSV 에 기록된 실행은 건너뛰므로 중단 후 다시 실행하면 이어서 진행한다.

로컬 Docker Compose 스택(127.0.0.1)에만 접속한다.
"""
import argparse
import csv
import http.cookiejar
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

import pymysql

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# RESULTS_SUFFIX: 설정을 바꿔 다시 측정할 때 결과를 별도 디렉터리(results/raw<suffix>)에 저장한다. 예: _pool20
RAW_DIR = os.path.join(ROOT, "results", "raw" + os.environ.get("RESULTS_SUFFIX", ""))
TMP_DIR = os.path.join(ROOT, "results", "tmp")

WAS_PORTS = {"was1": 18091, "was2": 18092, "was3": 18093}
LB_INTERNAL = {3: "http://lb:8080", 1: "http://lb:8081"}     # k6 컨테이너에서 보는 주소
LB_HOST = {3: "http://127.0.0.1:18080", 1: "http://127.0.0.1:18081"}
DB = dict(host="127.0.0.1", port=13306, user="root", password="root", database="enroll", autocommit=True)

STRATEGIES = ["SELECT_UPDATE", "PESSIMISTIC", "OPTIMISTIC", "ATOMIC"]
# (트래픽 처리, 동시성 방식, 라벨). 앞의 둘이 기존/개선 비교, 뒤의 둘은 효과 분리를 위한 교차 조합이다.
TRAFFIC_CONFIGS = [
    ("LEGACY", "SELECT_UPDATE", "legacy"),
    ("CAFFEINE", "ATOMIC", "improved"),
    ("LEGACY", "ATOMIC", "atomic_only"),
    ("CAFFEINE", "SELECT_UPDATE", "cache_only"),
]
RESULT_CODES = ["SUCCESS", "FULL", "FULL_CACHED", "DUPLICATE", "DUPLICATE_BLOCKED",
                "RETRY_EXHAUSTED", "DEADLOCK", "LOCK_TIMEOUT", "ERROR", "UNAUTHORIZED", "OTHER"]
BUSINESS_REJECTS = ["FULL", "FULL_CACHED", "DUPLICATE", "DUPLICATE_BLOCKED"]
SYSTEM_ERRORS = ["RETRY_EXHAUSTED", "DEADLOCK", "LOCK_TIMEOUT", "ERROR", "UNAUTHORIZED", "OTHER"]
SQL_TYPES = ["dup_select", "capacity_select", "capacity_select_for_update", "count_update",
             "versioned_update", "atomic_update", "enrollment_insert", "other"]
DB_STATUS = ["Innodb_row_lock_waits", "Innodb_row_lock_time", "Com_select", "Com_insert", "Com_update",
             "Com_commit", "Com_rollback"]
CONTAINERS = ["k6", "mysql", "lb", "was1", "was2", "was3"]

BURST_COURSE = 1
FILLER_ID_BASE = 9_000_000
USER_PARALLELISM = int(os.environ.get("K6_USER_PARALLELISM", "8"))
REPS = int(os.environ.get("REPS", "5"))

# 부하 발생기의 임시 포트 고갈 방지.
# 닫힌 연결의 포트는 TIME_WAIT(60초) 동안 재사용되지 않으므로, 버스트 실행이 연달아 수천 개씩 연결을 열면
# k6 컨테이너의 임시 포트(기본 32768~60999, 약 28,000개)가 바닥나 요청이 서버에 닿기 전에 실패한다.
# 최근 PORT_WINDOW_S 초 동안 연 연결 수를 추적해 예산을 넘기 전에 기다린다.
PORT_BUDGET = int(os.environ.get("K6_PORT_BUDGET", "18000"))
PORT_WINDOW_S = 65
_recent_conns = []   # (시각, 연결 수)


def reserve_connections(n):
    while True:
        now = time.time()
        _recent_conns[:] = [(t, c) for t, c in _recent_conns if now - t < PORT_WINDOW_S]
        if not _recent_conns or sum(c for _, c in _recent_conns) + n <= PORT_BUDGET:
            _recent_conns.append((now, n))
            return
        time.sleep(1)


# ---------------------------------------------------------------- 인프라 접근

def http_post(url):
    with urllib.request.urlopen(urllib.request.Request(url, method="POST"), timeout=30) as r:
        return r.read().decode()


def set_config(strategy, traffic):
    """모든 WAS 의 비교 대상을 전환하고 Caffeine 캐시와 실행 단위 최댓값을 초기화한다."""
    for port in WAS_PORTS.values():
        http_post(f"http://127.0.0.1:{port}/admin/config?strategy={strategy}&traffic={traffic}")


_conn = None


def db():
    global _conn
    if _conn is None or not _conn.open:
        _conn = pymysql.connect(**DB)
    return _conn


def reset_db(capacity=100, prefill=0):
    """수강신청 데이터 초기화. prefill > 0 이면 대상 강좌를 가상의 학생으로 미리 채운다(시나리오 B)."""
    with db().cursor() as c:
        c.execute("TRUNCATE TABLE enrollment")
        c.execute("UPDATE course SET enrolled_count = 0, version = 0")
        c.execute("UPDATE course SET capacity = %s WHERE id = %s", (capacity, BURST_COURSE))
        if prefill:
            c.executemany("INSERT INTO enrollment (student_id, course_id) VALUES (%s, %s)",
                          [(FILLER_ID_BASE + i, BURST_COURSE) for i in range(prefill)])
            c.execute("UPDATE course SET enrolled_count = %s WHERE id = %s", (prefill, BURST_COURSE))


def verify_db():
    """정합성 검증 (db/verify.sql 과 동일한 질의)."""
    with db().cursor() as c:
        c.execute("""
            SELECT COUNT(*),
                   COALESCE(SUM(GREATEST(COALESCE(e.cnt, 0) - c.capacity, 0)), 0),
                   COALESCE(SUM(GREATEST(c.enrolled_count - c.capacity, 0)), 0),
                   COALESCE(SUM(c.enrolled_count <> COALESCE(e.cnt, 0)), 0),
                   COALESCE(SUM(ABS(c.enrolled_count - COALESCE(e.cnt, 0))), 0),
                   COALESCE(SUM(COALESCE(e.cnt, 0)), 0),
                   COALESCE(SUM(c.enrolled_count), 0)
            FROM course c
            LEFT JOIN (SELECT course_id, COUNT(*) cnt FROM enrollment GROUP BY course_id) e ON e.course_id = c.id
        """)
        _, over_rows, over_counter, mismatch_courses, mismatch_total, rows, counter = c.fetchone()
        c.execute("""SELECT COALESCE(SUM(cnt - 1), 0) FROM
                     (SELECT COUNT(*) cnt FROM enrollment GROUP BY student_id, course_id HAVING COUNT(*) > 1) d""")
        dup = c.fetchone()[0]
    return {
        "db_enrollment_rows": int(rows),
        "db_enrolled_count_sum": int(counter),
        "oversold_rows": int(over_rows),            # 정원을 넘겨 생성된 수강신청 행 수
        "oversold_counter": int(over_counter),      # 정원을 넘긴 신청 인원 카운터 초과분
        "duplicate_rows": int(dup),                 # 동일 학생·강좌 중복 행 수
        "count_mismatch_courses": int(mismatch_courses),
        "count_mismatch_total": int(mismatch_total),  # |신청 인원 - 실제 행 수| 합
    }


def scrape(port):
    """/actuator/prometheus 를 읽어 {지표명{라벨}: 값} 으로 반환한다."""
    out = {}
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/actuator/prometheus", timeout=30) as r:
        for line in r.read().decode().splitlines():
            if line.startswith(("enroll_", "hikaricp_connections_acquire")):
                key, _, val = line.rpartition(" ")
                out[key] = float(val)
    return out


_container_ids = {}


def container_id(service):
    if service not in _container_ids:
        _container_ids[service] = subprocess.check_output(
            ["docker", "compose", "ps", "-q", service], cwd=ROOT, text=True).strip()
    return _container_ids[service]


def cpu_ns(service):
    """컨테이너 누적 CPU 시간(ns). cgroup 을 읽을 수 없는 환경이면 None."""
    cid = container_id(service)
    for path, parse in (
        (f"/sys/fs/cgroup/cpuacct/docker/{cid}/cpuacct.usage", lambda s: int(s)),
        (f"/sys/fs/cgroup/system.slice/docker-{cid}.scope/cpu.stat",
         lambda s: int(s.split("usage_usec")[1].split()[0]) * 1000),
        (f"/sys/fs/cgroup/docker/{cid}/cpu.stat",
         lambda s: int(s.split("usage_usec")[1].split()[0]) * 1000),
    ):
        try:
            with open(path) as f:
                return parse(f.read())
        except (OSError, IndexError, ValueError):
            continue
    return None


def snapshot():
    snap = {"t": time.time(), "was": {n: scrape(p) for n, p in WAS_PORTS.items()}}
    with db().cursor() as c:
        c.execute("SHOW GLOBAL STATUS WHERE Variable_name IN (%s)" % ",".join(["%s"] * len(DB_STATUS)), DB_STATUS)
        snap["db"] = {k: int(v) for k, v in c.fetchall()}
    snap["cpu"] = {s: cpu_ns(s) for s in CONTAINERS}
    return snap


def run_k6(script, env, tag):
    out = f"/results/tmp/{tag}.json"
    cmd = ["docker", "exec"]
    for k, v in {**env, "OUT": out}.items():
        cmd += ["-e", f"{k}={v}"]
    cmd += [container_id("k6"), "k6", "run", "-q", f"/scripts/{script}"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    path = os.path.join(TMP_DIR, f"{tag}.json")
    if not os.path.exists(path):
        raise RuntimeError(f"k6 produced no summary: {p.stdout[-500:]} {p.stderr[-500:]}")
    with open(path) as f:
        data = json.load(f)
    os.remove(path)
    return data


# ---------------------------------------------------------------- 지표 계산

def k6_metric(data, name, stat, default=0.0):
    return data["metrics"].get(name, {}).get("values", {}).get(stat, default)


def was_delta(before, after, prefix):
    """모든 WAS 에 걸친 누적 카운터 증가분 합."""
    total = 0.0
    for name in WAS_PORTS:
        for key, val in after["was"][name].items():
            if key.startswith(prefix):
                total += val - before["was"][name].get(key, 0.0)
    return total


def was_gauges(after, prefix):
    return [v for name in WAS_PORTS for k, v in after["was"][name].items() if k.startswith(prefix)]


def collect(before, after, k6, window_s):
    """k6 요약과 전후 스냅샷으로부터 한 실행의 측정 행을 만든다. window_s: 부하가 실제로 걸린 시간(초)."""
    row = {}
    counts = {c: int(k6_metric(k6, f"res_{c}", "count")) for c in RESULT_CODES}
    total = sum(counts.values())
    row["http_requests"] = total
    for c in RESULT_CODES:
        row[f"res_{c}"] = counts[c]
    row["business_rejects"] = sum(counts[c] for c in BUSINESS_REJECTS)
    row["system_errors"] = sum(counts[c] for c in SYSTEM_ERRORS)
    row["cache_blocked_duplicates"] = counts["DUPLICATE_BLOCKED"]
    row["login_fail"] = int(k6_metric(k6, "login_fail", "count"))

    row["window_s"] = round(window_s, 3)
    row["tps_total"] = round(total / window_s, 2) if window_s else 0
    row["tps_success"] = round(counts["SUCCESS"] / window_s, 2) if window_s else 0
    row["tps_failed"] = round((total - counts["SUCCESS"]) / window_s, 2) if window_s else 0
    for stat, col in (("avg", "lat_avg_ms"), ("med", "lat_p50_ms"), ("p(95)", "lat_p95_ms"),
                      ("p(99)", "lat_p99_ms"), ("max", "lat_max_ms")):
        row[col] = round(k6_metric(k6, "enroll_duration", stat), 3)
    row["lat_success_p95_ms"] = round(k6_metric(k6, "enroll_success_duration", "p(95)"), 3)

    # 애플리케이션(Micrometer) 지표: 수강신청 요청 스레드에서 발생한 것만 집계된다.
    row["app_requests"] = int(was_delta(before, after, "enroll_requests_total"))
    row["db_access_requests"] = int(was_delta(before, after, "enroll_db_access_requests_total"))
    sql_total = 0
    for t in SQL_TYPES:
        n = int(sum(after["was"][w].get(k, 0) - before["was"][w].get(k, 0)
                    for w in WAS_PORTS for k in after["was"][w]
                    if k.startswith("enroll_sql_total{") and f'type="{t}"' in k))
        row[f"sql_{t}"] = n
        sql_total += n
    row["sql_total"] = sql_total
    row["capacity_selects"] = row["sql_capacity_select"] + row["sql_capacity_select_for_update"]

    acq = was_delta(before, after, "enroll_connection_acquire_count_total")
    acq_ns = was_delta(before, after, "enroll_connection_acquire_nanos_total")
    row["conn_acquire_count"] = int(acq)
    row["conn_wait_avg_ms"] = round(acq_ns / acq / 1e6, 4) if acq else 0
    row["conn_wait_max_ms"] = round(max(was_gauges(after, "enroll_connection_acquire_max_nanos") or [0]) / 1e6, 3)
    # 사용 중 커넥션: 10ms 샘플 합 → 부하 구간 시간 평균 (전체 WAS 합)
    active_sum = was_delta(before, after, "enroll_pool_active_sum_total")
    row["conn_active_avg"] = round(active_sum * 0.01 / window_s, 2) if window_s else 0
    row["conn_active_max_per_was"] = int(max(was_gauges(after, "enroll_pool_active_max") or [0]))
    row["conn_pending_max_per_was"] = int(max(was_gauges(after, "enroll_pool_pending_max") or [0]))

    row["optimistic_conflicts"] = int(was_delta(before, after, "enroll_optimistic_conflicts_total"))
    row["optimistic_retries"] = int(was_delta(before, after, "enroll_optimistic_retries_total"))
    row["optimistic_exhausted"] = int(was_delta(before, after, "enroll_optimistic_exhausted_total"))

    # DB 서버 측 지표 (교차 검증용 포함)
    d = {k: after["db"][k] - before["db"][k] for k in DB_STATUS}
    row["db_lock_waits"] = d["Innodb_row_lock_waits"]
    row["db_lock_wait_total_ms"] = d["Innodb_row_lock_time"]
    row["db_lock_wait_avg_ms"] = round(d["Innodb_row_lock_time"] / d["Innodb_row_lock_waits"], 2) \
        if d["Innodb_row_lock_waits"] else 0
    row["db_com_select"] = d["Com_select"]
    row["db_com_insert"] = d["Com_insert"]
    row["db_com_update"] = d["Com_update"]
    row["db_com_commit"] = d["Com_commit"]
    row["db_com_rollback"] = d["Com_rollback"]

    # 컨테이너별 CPU 사용량(코어 수 환산). 스냅샷 사이 전체 구간 기준.
    wall = after["t"] - before["t"]
    for s in CONTAINERS:
        b, a = before["cpu"][s], after["cpu"][s]
        row[f"cpu_{s}"] = round((a - b) / 1e9 / wall, 3) if a is not None and b is not None else ""
    return row


# ---------------------------------------------------------------- CSV

class Results:
    def __init__(self, suite, key_cols):
        os.makedirs(RAW_DIR, exist_ok=True)
        self.path = os.path.join(RAW_DIR, f"{suite}.csv")
        self.key_cols = key_cols
        self.done = set()
        if os.path.exists(self.path):
            with open(self.path, newline="") as f:
                for r in csv.DictReader(f):
                    self.done.add(tuple(str(r[k]) for k in key_cols))

    def has(self, row):
        return tuple(str(row[k]) for k in self.key_cols) in self.done

    def add(self, row):
        new = not os.path.exists(self.path)
        with open(self.path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(row.keys()))
            if new:
                w.writeheader()
            w.writerow(row)
        self.done.add(tuple(str(row[k]) for k in self.key_cols))


# ---------------------------------------------------------------- 실행 단위

def burst_once(key, capacity, prefill=0, late_users=0):
    """버스트 1회 실행. key: suite 식별 컬럼(was, strategy, traffic, users, reqs_per_user, mode 포함)."""
    conns = key["users"] * (min(USER_PARALLELISM, key["reqs_per_user"]) if key["mode"] == "concurrent" else 1)
    for attempt in range(3):
        reserve_connections(conns)
        reset_db(capacity, prefill)
        set_config(key["strategy"], key["traffic"])
        env = {
            "BASE_URL": LB_INTERNAL[key["was"]], "USERS": key["users"], "REQS": key["reqs_per_user"],
            "MODE": key["mode"], "PARALLELISM": USER_PARALLELISM, "COURSE_ID": BURST_COURSE,
            "ID_OFFSET": 0, "LEAD_MS": 1500 + key["users"] * 3,
        }
        before = snapshot()
        k6 = run_k6("burst.js", env, "burst")
        after = snapshot()
        late_starts = int(k6_metric(k6, "late_starts", "count"))
        # 유효성: 모든 VU 가 시작 시각 전에 준비됐고, 로그인 실패나 서버에 닿지 못한 요청(OTHER)이 없어야 한다.
        invalid = late_starts + int(k6_metric(k6, "login_fail", "count")) + int(k6_metric(k6, "res_OTHER", "count"))
        if invalid == 0:
            break
        print(f"    retry: invalid run (late_starts/login_fail/unreached requests = {invalid})", flush=True)
        time.sleep(PORT_WINDOW_S)
    burst_s = k6_metric(k6, "finish_offset_ms", "max") / 1000.0
    row = dict(key)
    row.update({"capacity": capacity, "prefilled": prefill, "late_starts": late_starts,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    row.update(collect(before, after, k6, burst_s))
    # 정원 마감 이후 추가 요청: 버스트가 끝난 뒤 다른 학생들이 한 번씩 더 신청한다.
    row["late_requests"] = row["late_success"] = 0
    if late_users:
        reserve_connections(late_users)
        k6_late = run_k6("burst.js", {**env, "USERS": late_users, "REQS": 1, "MODE": "seq",
                                      "ID_OFFSET": 500_000, "LEAD_MS": 1500}, "late")
        row["late_requests"] = sum(int(k6_metric(k6_late, f"res_{c}", "count")) for c in RESULT_CODES)
        row["late_success"] = int(k6_metric(k6_late, "res_SUCCESS", "count"))
    row.update(verify_db())
    return row


def perf_once(key, vus, duration_s, courses, closed=False, rate=0, limited_capacity=0):
    """지속 부하 1회. closed=True 면 대상 강좌를 100/100 으로 채워 두고 그 강좌에만 요청한다.
    rate > 0 이면 고정 VU 대신 초당 rate 건의 고정 도착률로 부하를 건다(vus 는 VU 상한).
    limited_capacity > 0 이면 정원이 그 값인 강좌 1개에 매 요청마다 다른 학생이 신청한다(부하 도중 마감)."""
    reset_db(capacity=limited_capacity or 100, prefill=100 if closed else 0)
    set_config(key["strategy"], key["traffic"])
    env = {"BASE_URL": LB_INTERNAL[key["was"]], "VUS": vus, "DURATION": f"{duration_s}s", "COURSES": courses}
    if limited_capacity:
        env.update({"COURSES": 1, "COURSE_BASE": BURST_COURSE})
    if closed:
        env["FIXED_COURSE"] = BURST_COURSE
    if rate:
        env.update({"RATE": rate, "MAX_VUS": vus})
        reserve_connections(vus)
    before = snapshot()
    k6 = run_k6("perf.js", env, "perf")
    after = snapshot()
    row = dict(key)
    row.update({"vus": vus, "duration_s": duration_s, "courses": courses,
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    if limited_capacity:
        row["capacity"] = limited_capacity
    if rate:
        # 투입 구간(duration_s) 동안 보내려던 요청 수 대비 실제로 보낸 수와 그 구간 안에 성공한 비율을 본다.
        row.update({"target_rps": rate, "target_requests": rate * duration_s,
                    "dropped_iterations": int(k6_metric(k6, "dropped_iterations", "count")),
                    "vus_peak": int(k6_metric(k6, "vus_max", "max"))})
    row.update(collect(before, after, k6, k6["state"]["testRunDurationMs"] / 1000.0))
    row.update(verify_db())
    return row


def warmup():
    """JVM(JIT)·DB 버퍼 예열. 모든 방식의 코드 경로를 두 LB 경로로 한 번씩 실행한다. 결과는 버린다."""
    print("[warmup] start", flush=True)
    for was in (3, 1):
        for strategy in STRATEGIES:
            for traffic in ("OFF", "LEGACY", "CAFFEINE"):
                reset_db(capacity=100)
                set_config(strategy, traffic)
                run_k6("perf.js", {"BASE_URL": LB_INTERNAL[was], "VUS": 50, "DURATION": "5s", "COURSES": 20}, "warm")
                run_k6("burst.js", {"BASE_URL": LB_INTERNAL[was], "USERS": 300, "REQS": 3, "MODE": "concurrent",
                                    "PARALLELISM": USER_PARALLELISM, "COURSE_ID": BURST_COURSE,
                                    "LEAD_MS": 2500}, "warm")
    reset_db()
    print("[warmup] done", flush=True)


def log(suite, i, n, row, extra=""):
    print(f"[{suite}] {i}/{n} rep={row['rep']} was={row['was']} {row['strategy']}/{row['traffic']} {extra} "
          f"req={row['http_requests']} ok={row['res_SUCCESS']} sql={row['sql_total']} "
          f"p95={row['lat_p95_ms']}ms oversold={row['oversold_rows']} syserr={row['system_errors']}", flush=True)


def run_cells(suite, key_cols, cells, runner):
    res = Results(suite, key_cols)
    # ONLY_WAS: 해당 WAS 수의 조건만 실행한다(구성마다 WAS 를 다른 설정으로 기동해야 할 때).
    only_was = os.environ.get("ONLY_WAS")
    if only_was:
        cells = [c for c in cells if str(c["was"]) == only_was]
    plan = [dict(c, rep=rep) for rep in range(1, REPS + 1) for c in cells]
    for i, key in enumerate(plan, 1):
        key = {"suite": suite, **key}
        if res.has(key):
            continue
        row = runner(key)
        res.add(row)
        log(suite, i, len(plan), row,
            f"users={row.get('users', row.get('vus'))} reqs={row.get('reqs_per_user', '-')} {row.get('mode', '')}")


# ---------------------------------------------------------------- 스위트

BURST_KEYS = ["suite", "rep", "was", "config", "strategy", "traffic", "users", "reqs_per_user", "mode"]


def suite_traffic_a():
    """시나리오 A: 동일 사용자 중복 요청. 정원을 넉넉히 두어 각 사용자의 첫 요청은 성공할 수 있게 한다."""
    cells = []
    for users in (100, 500, 1000):
        for reqs in (1, 5, 10, 20):
            for mode in (("seq",) if reqs == 1 else ("seq", "concurrent")):
                for traffic, strategy, label in TRAFFIC_CONFIGS:
                    cells.append(dict(was=3, config=label, strategy=strategy, traffic=traffic,
                                      users=users, reqs_per_user=reqs, mode=mode))
    # TRAFFIC_A_USERS / TRAFFIC_A_CONFIGS / TRAFFIC_A_MODES: 쉼표로 구분해 일부 조건만 실행한다(reqs=1 은 항상 포함).
    for env_key, col in (("TRAFFIC_A_USERS", "users"), ("TRAFFIC_A_CONFIGS", "config"), ("TRAFFIC_A_MODES", "mode")):
        only = os.environ.get(env_key)
        if only:
            cells = [c for c in cells if str(c[col]) in only.split(",")
                     or (col == "mode" and c["reqs_per_user"] == 1)]
    run_cells("traffic_a", BURST_KEYS, cells, lambda k: burst_once(k, capacity=2000))


def suite_traffic_b():
    """시나리오 B: 이미 정원이 찬 강좌(100/100)에 집중 요청. 중복 없음(1회)과 중복 포함(5회 동시)을 분리."""
    cells = []
    for users in (100, 500, 1000):
        for reqs, mode in ((1, "seq"), (5, "concurrent")):
            for traffic, strategy, label in TRAFFIC_CONFIGS:
                cells.append(dict(was=3, config=label, strategy=strategy, traffic=traffic,
                                  users=users, reqs_per_user=reqs, mode=mode))
    run_cells("traffic_b", BURST_KEYS, cells, lambda k: burst_once(k, capacity=100, prefill=100))


def suite_oversell():
    """정원 초과 방지: 정원 100, 서로 다른 사용자 N명이 1회씩 동시 신청 후 50명이 추가 신청. 트래픽 처리 OFF."""
    cells = []
    for was in (1, 3):
        for users in (100, 500, 1000):
            for strategy in STRATEGIES:
                cells.append(dict(was=was, config=strategy.lower(), strategy=strategy, traffic="OFF",
                                  users=users, reqs_per_user=1, mode="seq"))
    run_cells("oversell", BURST_KEYS, cells, lambda k: burst_once(k, capacity=100, late_users=50))


def suite_dup_strategy():
    """동일 사용자 중복 신청(방식별): 100명이 10회씩 동시 요청. 캐시 없이 DB 유니크 제약만으로 방어."""
    cells = [dict(was=3, config=s.lower(), strategy=s, traffic="OFF", users=100, reqs_per_user=10,
                  mode="concurrent") for s in STRATEGIES]
    run_cells("dup_strategy", BURST_KEYS, cells, lambda k: burst_once(k, capacity=2000))


PERF_KEYS = ["suite", "rep", "was", "config", "strategy", "traffic"]


def _suite_perf(suite, courses):
    vus = int(os.environ.get("PERF_VUS", "100"))
    duration = int(os.environ.get("PERF_DURATION", "20"))
    cells = [dict(was=was, config=s.lower(), strategy=s, traffic="OFF")
             for was in (1, 3) for s in STRATEGIES]
    run_cells(suite, PERF_KEYS, cells, lambda k: perf_once(k, vus, duration, courses))


def _suite_rate(suite, courses):
    rate = int(os.environ.get("RATE_RPS", "1000"))
    max_vus = int(os.environ.get("RATE_MAX_VUS", "2000"))
    duration = int(os.environ.get("PERF_DURATION", "20"))
    cells = [dict(was=was, config=s.lower(), strategy=s, traffic="OFF")
             for was in (1, 3) for s in STRATEGIES]
    run_cells(suite, PERF_KEYS, cells, lambda k: perf_once(k, max_vus, duration, courses, rate=rate))


def suite_rate():
    """고정 도착률(기본 1,000 RPS): 정원이 충분한 강좌 20개에 분산."""
    _suite_rate("rate", 20)


def suite_rate_hot():
    """고정 도착률(기본 1,000 RPS): 정원이 충분한 강좌 1개에 집중."""
    _suite_rate("rate_hot", 1)


def suite_perf():
    """지속 부하: 정원이 충분한 강좌 20개에 분산. 모든 요청이 성공 가능."""
    _suite_perf("perf", 20)


def suite_perf_hot():
    """지속 부하: 정원이 충분한 강좌 1개에 집중(행 잠금 경합 최대)."""
    _suite_perf("perf_hot", 1)


def suite_rollback():
    """등록 실패 시 정원 증가 롤백 검증.

    한 학생이 신청에 성공한 뒤 같은 강좌를 5회 더 신청한다(사전 중복 확인 없음).
    방식 C·D 는 인원 증가 UPDATE 가 먼저 실행된 뒤 INSERT 가 유니크 제약으로 실패하므로,
    트랜잭션이 롤백되지 않으면 신청 인원이 실제 행 수보다 커진다.
    """
    res_path = os.path.join(RAW_DIR, "rollback.csv")
    rows = []
    for strategy in STRATEGIES:
        reset_db(capacity=10)
        set_config(strategy, "OFF")
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

        def post(path):
            try:
                with opener.open(urllib.request.Request(LB_HOST[3] + path, method="POST"), timeout=30) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                return json.loads(e.read())

        post("/api/login?studentId=42")
        before = snapshot()
        first = post(f"/api/enrollments?courseId={BURST_COURSE}")["result"]
        dups = [post(f"/api/enrollments?courseId={BURST_COURSE}")["result"] for _ in range(5)]
        after = snapshot()
        v = verify_db()
        increments = sum(
            after["was"][w].get(k, 0) - before["was"][w].get(k, 0) for w in WAS_PORTS for k in after["was"][w]
            if k.startswith("enroll_sql_total{") and any(f'type="{t}"' in k for t in
                                                         ("count_update", "versioned_update", "atomic_update")))
        row = {
            "strategy": strategy, "first_result": first, "duplicate_results": "|".join(dups),
            "count_increment_updates_executed": int(increments),
            "db_rollbacks": after["db"]["Com_rollback"] - before["db"]["Com_rollback"],
            "enrolled_count": v["db_enrolled_count_sum"], "enrollment_rows": v["db_enrollment_rows"],
            "passed": first == "SUCCESS" and all(d == "DUPLICATE" for d in dups)
                      and v["db_enrolled_count_sum"] == 1 and v["db_enrollment_rows"] == 1,
        }
        rows.append(row)
        print(f"[rollback] {row}", flush=True)
    with open(res_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def suite_perf_closed():
    """지속 부하: 이미 마감된 강좌(100/100)에 100명이 계속 요청. 마감 캐시 유무에 따른 처리량·응답시간 비교."""
    vus = int(os.environ.get("PERF_VUS", "100"))
    duration = int(os.environ.get("PERF_DURATION", "20"))
    cells = [dict(was=3, config=label, strategy=strategy, traffic=traffic)
             for traffic, strategy, label in TRAFFIC_CONFIGS]
    run_cells("perf_closed", PERF_KEYS, cells, lambda k: perf_once(k, vus, duration, 1, closed=True))


def suite_traffic_cap50():
    """정원 50 강좌에 1,000명이 1인당 1·5·10·20건씩 동시 요청. 기존(legacy) vs 개선(improved).
    중복 요청 차단과 마감 캐시가 함께 작동하는 조건이다."""
    # TRAFFIC_CAP_CAPACITY: 정원(기본 50), TRAFFIC_CAP_REQS: 1인당 요청 수 목록(기본 1,5,10,20)
    capacity = int(os.environ.get("TRAFFIC_CAP_CAPACITY", "50"))
    reqs_list = [int(x) for x in os.environ.get("TRAFFIC_CAP_REQS", "1,5,10,20").split(",")]
    cells = [dict(was=3, config=label, strategy=strategy, traffic=traffic, users=1000, reqs_per_user=reqs,
                  mode="seq" if reqs == 1 else "concurrent")
             for reqs in reqs_list
             for traffic, strategy, label in TRAFFIC_CONFIGS if label in ("legacy", "improved")]
    run_cells("traffic_cap50", BURST_KEYS, cells, lambda k: burst_once(k, capacity=capacity))


def suite_traffic_cap50_rate():
    """정원 50 강좌에 고정 도착률(기본 1,000 RPS)로 매번 다른 학생이 신청. 기존(legacy) vs 개선(improved)."""
    rate = int(os.environ.get("RATE_RPS", "1000"))
    max_vus = int(os.environ.get("RATE_MAX_VUS", "2000"))
    duration = int(os.environ.get("PERF_DURATION", "20"))
    cells = [dict(was=3, config=label, strategy=strategy, traffic=traffic)
             for traffic, strategy, label in TRAFFIC_CONFIGS if label in ("legacy", "improved")]
    run_cells("traffic_cap50_rate", PERF_KEYS, cells,
              lambda k: perf_once(k, max_vus, duration, 1, rate=rate, limited_capacity=50))


CAP50_STRATEGIES = ("PESSIMISTIC", "ATOMIC")


def suite_cap50_burst():
    """정원 50 + 마감 캐시(CAFFEINE): 비관적 락 vs 원자적 UPDATE. N명이 1회씩 동시 신청 후 50명이 추가 신청."""
    cells = [dict(was=was, config=s.lower(), strategy=s, traffic="CAFFEINE", users=users, reqs_per_user=1, mode="seq")
             for was in (1, 3) for users in (100, 500, 1000) for s in CAP50_STRATEGIES]
    run_cells("cap50_burst", BURST_KEYS, cells, lambda k: burst_once(k, capacity=50, late_users=50))


def suite_cap50_rate():
    """정원 50 + 마감 캐시(CAFFEINE): 비관적 락 vs 원자적 UPDATE. 고정 도착률(기본 1,000 RPS)로 매번 다른 학생이 신청."""
    rate = int(os.environ.get("RATE_RPS", "1000"))
    max_vus = int(os.environ.get("RATE_MAX_VUS", "2000"))
    duration = int(os.environ.get("PERF_DURATION", "20"))
    cells = [dict(was=was, config=s.lower(), strategy=s, traffic="CAFFEINE")
             for was in (1, 3) for s in CAP50_STRATEGIES]
    run_cells("cap50_rate", PERF_KEYS, cells,
              lambda k: perf_once(k, max_vus, duration, 1, rate=rate, limited_capacity=50))


SUITES = {
    "traffic_cap50": suite_traffic_cap50,
    "traffic_cap50_rate": suite_traffic_cap50_rate,
    "cap50_burst": suite_cap50_burst,
    "cap50_rate": suite_cap50_rate,
    "rollback": suite_rollback,
    "oversell": suite_oversell,
    "dup_strategy": suite_dup_strategy,
    "perf": suite_perf,
    "perf_hot": suite_perf_hot,
    "perf_closed": suite_perf_closed,
    "rate": suite_rate,
    "rate_hot": suite_rate_hot,
    "traffic_b": suite_traffic_b,
    "traffic_a": suite_traffic_a,
}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("suites", nargs="*", default=[s for s in SUITES if not s.startswith(("rate", "cap50", "traffic_cap50"))], help=f"실행할 스위트: {', '.join(SUITES)}")
    ap.add_argument("--no-warmup", action="store_true", help="예열 생략")
    args = ap.parse_args()
    for s in args.suites:
        if s not in SUITES:
            sys.exit(f"unknown suite: {s}")
    os.makedirs(TMP_DIR, exist_ok=True)
    if not args.no_warmup:
        warmup()
    for s in args.suites:
        t = time.time()
        SUITES[s]()
        print(f"[{s}] finished in {time.time() - t:.0f}s", flush=True)
    reset_db()


if __name__ == "__main__":
    main()
