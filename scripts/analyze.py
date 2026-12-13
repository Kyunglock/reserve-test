#!/usr/bin/env python3
"""results/raw/*.csv 를 집계해 results/summary/*.csv 와 results/graphs/*.png 를 만든다.

- 요약: 반복 실행을 조건별로 묶어 지표마다 중앙값(median), 표준편차(stdev), 최솟값, 최댓값, 반복 수(n)를 기록한다.
- 감소율: (기존 - 비교 대상) / 기존 x 100. 조건별 중앙값으로 계산한다.
- 그래프의 막대 높이는 중앙값, 오차 막대는 반복 실행의 최솟값~최댓값이다.
그래프 글꼴 호환성을 위해 그래프 안의 문구는 영어로 쓴다.
"""
import csv
import os
import statistics
from collections import defaultdict

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUFFIX = os.environ.get("RESULTS_SUFFIX", "")   # bench.py 와 같은 값. 예: _pool20
RAW = os.path.join(ROOT, "results", "raw" + SUFFIX)
SUMMARY = os.path.join(ROOT, "results", "summary" + SUFFIX)
GRAPHS = os.path.join(ROOT, "results", "graphs" + SUFFIX)

KEYS = ["suite", "was", "config", "strategy", "traffic", "users", "reqs_per_user", "mode",
        "capacity", "prefilled", "vus", "duration_s", "courses", "target_rps", "target_requests"]
SKIP = {"rep", "ts"}

# 계열 색: 고정 순서로 배정 (계열이 바뀌어도 색이 따라가도록 이름에 묶는다)
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
STRATEGY_STYLE = {
    "SELECT_UPDATE": ("A. SELECT then UPDATE", "#257de0"),
    "PESSIMISTIC": ("B. Pessimistic lock", "#f47230"),
    "OPTIMISTIC": ("C. Optimistic lock", "#00b894"),
    "ATOMIC": ("D. Atomic UPDATE", "#f2a600"),
}
CONFIG_STYLE = {
    "legacy": ("Legacy (DB dup-check + A)", "#257de0"),
    "improved": ("Improved (Caffeine + D)", "#f47230"),
    "atomic_only": ("DB dup-check + D", "#00b894"),
    "cache_only": ("Caffeine + A", "#f2a600"),
}


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def load(suite):
    path = os.path.join(RAW, f"{suite}.csv")
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def summarize(rows):
    """조건별 집계. 반환: [(key dict, {metric: {median, stdev, min, max, n}})]"""
    if not rows:
        return []
    keys = [k for k in KEYS if k in rows[0]]
    metrics = [c for c in rows[0] if c not in keys and c not in SKIP and num(rows[0][c]) is not None]
    groups = defaultdict(list)
    for r in rows:
        groups[tuple(r[k] for k in keys)].append(r)
    out = []
    for gk, grp in groups.items():
        stats = {}
        for m in metrics:
            vals = [num(r[m]) for r in grp if num(r[m]) is not None]
            if not vals:
                continue
            stats[m] = {"median": statistics.median(vals), "mean": statistics.fmean(vals),
                        "stdev": statistics.stdev(vals) if len(vals) > 1 else 0.0,
                        "min": min(vals), "max": max(vals), "n": len(vals)}
        out.append((dict(zip(keys, gk)), stats))
    return out


def fmt(x):
    return f"{x:.3f}".rstrip("0").rstrip(".") if isinstance(x, float) else x


def write_summary(suite, summary):
    if not summary:
        return
    keys = list(summary[0][0].keys())
    metrics = list(summary[0][1].keys())
    path = os.path.join(SUMMARY, f"{suite}_summary.csv")
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(keys + ["n"] + [f"{m}_{s}" for m in metrics for s in ("median", "stdev", "min", "max")])
        for key, stats in summary:
            n = next(iter(stats.values()))["n"]
            w.writerow([key[k] for k in keys] + [n] + [
                fmt(stats[m][s]) if m in stats else "" for m in metrics for s in ("median", "stdev", "min", "max")])
    print("wrote", os.path.relpath(path, ROOT))


def find(summary, **cond):
    for key, stats in summary:
        if all(str(key.get(k)) == str(v) for k, v in cond.items()):
            return stats
    return None


def reduction(base, other):
    return round((base - other) / base * 100, 2) if base else ""


def write_reduction(suite, summary):
    """기존(legacy) 대비 DB 접근 요청 수 / SQL 실행 횟수 / 정원 확인 SELECT 감소율."""
    if not summary:
        return
    cells = sorted({(int(k["users"]), int(k["reqs_per_user"]), k["mode"]) for k, _ in summary})
    path = os.path.join(SUMMARY, f"{suite}_reduction.csv")
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["suite", "users", "reqs_per_user", "mode", "compared_config", "http_requests",
                    "legacy_db_access_requests", "db_access_requests", "db_access_reduction_pct",
                    "legacy_sql_total", "sql_total", "sql_reduction_pct",
                    "legacy_capacity_selects", "capacity_selects", "capacity_select_reduction_pct",
                    "legacy_lat_p95_ms", "lat_p95_ms", "legacy_lat_p99_ms", "lat_p99_ms"])
        for users, reqs, mode in cells:
            base = find(summary, users=users, reqs_per_user=reqs, mode=mode, config="legacy")
            if not base:
                continue
            for cfg in ("improved", "atomic_only", "cache_only"):
                s = find(summary, users=users, reqs_per_user=reqs, mode=mode, config=cfg)
                if not s:
                    continue
                b = {m: base[m]["median"] for m in base}
                o = {m: s[m]["median"] for m in s}
                w.writerow([suite, users, reqs, mode, cfg, fmt(o["http_requests"]),
                            fmt(b["db_access_requests"]), fmt(o["db_access_requests"]),
                            reduction(b["db_access_requests"], o["db_access_requests"]),
                            fmt(b["sql_total"]), fmt(o["sql_total"]), reduction(b["sql_total"], o["sql_total"]),
                            fmt(b["capacity_selects"]), fmt(o["capacity_selects"]),
                            reduction(b["capacity_selects"], o["capacity_selects"]),
                            fmt(b["lat_p95_ms"]), fmt(o["lat_p95_ms"]), fmt(b["lat_p99_ms"]), fmt(o["lat_p99_ms"])])
    print("wrote", os.path.relpath(path, ROOT))


# ---------------------------------------------------------------- 그래프

def style_axes(ax, ylabel, title):
    ax.set_title(title, fontsize=10, color=INK, loc="left")
    ax.set_ylabel(ylabel, fontsize=9, color=INK2)
    ax.tick_params(colors=INK2, labelsize=8, length=0)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)


def grouped_bars(ax, categories, series, value, styles, ylabel, title, labels=True, log=False):
    """categories: x 축 항목, series: 계열 키, value(cat, series) -> stats dict 또는 None."""
    n = len(series)
    width = 0.8 / n
    for i, s in enumerate(series):
        xs, ys, lo, hi = [], [], [], []
        for j, c in enumerate(categories):
            st = value(c, s)
            if st is None:
                continue
            xs.append(j - 0.4 + width * (i + 0.5))
            ys.append(st["median"])
            lo.append(st["median"] - st["min"])
            hi.append(st["max"] - st["median"])
        name, color = styles[s]
        ax.bar(xs, ys, width * 0.88, color=color, label=name, yerr=[lo, hi],
               error_kw={"ecolor": INK2, "elinewidth": 0.8, "capsize": 1.5})
        if labels:
            for x, y in zip(xs, ys):
                ax.annotate(f"{y:,.0f}" if abs(y) >= 10 or y == 0 else f"{y:.1f}", (x, y), ha="center",
                            va="bottom", fontsize=6.5, color=INK, xytext=(0, 2), textcoords="offset points")
    ax.set_xticks(range(len(categories)))
    ax.set_xticklabels([str(c) for c in categories])
    if log:
        ax.set_yscale("symlog", linthresh=10)
    style_axes(ax, ylabel, title)


def finish(fig, axes, name, suptitle, note):
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 0.94), ncol=len(labels),
               frameon=False, fontsize=8.5)
    fig.suptitle(suptitle, fontsize=12, color=INK, x=0.01, ha="left", y=0.995)
    fig.text(0.01, 0.005, note, fontsize=7.5, color=INK2, ha="left", va="bottom")
    fig.tight_layout(rect=(0, 0.03, 1, 0.9))
    path = os.path.join(GRAPHS, name)
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)
    print("wrote", os.path.relpath(path, ROOT))


NOTE = "Bars: median of repeated runs. Error bars: min-max."


def graph_traffic_a(summary):
    if not summary:
        return
    configs = list(CONFIG_STYLE)
    cats = [(1, "seq"), (5, "concurrent"), (10, "concurrent"), (20, "concurrent")]
    for metric, ylabel, fname, title in (
        ("db_access_requests", "requests that reached the DB", "traffic_a_db_access.png",
         "Scenario A (duplicate requests, 3 WAS): HTTP requests that acquired a DB connection"),
        ("sql_total", "SQL statements executed", "traffic_a_sql.png",
         "Scenario A (duplicate requests, 3 WAS): SQL statements executed"),
        ("lat_p95_ms", "p95 response time (ms)", "traffic_a_p95.png",
         "Scenario A (duplicate requests, 3 WAS): p95 response time"),
    ):
        fig, axes = plt.subplots(1, 3, figsize=(15, 4.6))
        for ax, users in zip(axes, (100, 500, 1000)):
            grouped_bars(ax, cats, configs,
                         lambda c, s, u=users: (find(summary, users=u, reqs_per_user=c[0], mode=c[1], config=s)
                                                or {}).get(metric),
                         CONFIG_STYLE, ylabel, f"{users} users")
            ax.set_xticklabels([f"{r} req/user" for r, _ in cats])
        finish(fig, axes, fname, title,
               NOTE + " Each user sends its requests concurrently (1 req/user: single request).")

    # 감소율: 기존 → 개선
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4))
    for ax, metric, title in ((axes[0], "db_access_requests", "DB-reaching requests: reduction vs legacy"),
                              (axes[1], "sql_total", "SQL statements: reduction vs legacy")):
        for users, color in ((100, "#84b9f3"), (500, "#257de0"), (1000, "#0e3d7e")):
            xs, ys = [], []
            for reqs, mode in cats:
                b = find(summary, users=users, reqs_per_user=reqs, mode=mode, config="legacy")
                o = find(summary, users=users, reqs_per_user=reqs, mode=mode, config="improved")
                if b and o and b[metric]["median"]:
                    xs.append(reqs)
                    ys.append((b[metric]["median"] - o[metric]["median"]) / b[metric]["median"] * 100)
            ax.plot(xs, ys, color=color, linewidth=2, marker="o", markersize=6, label=f"{users} users")
            if users == 1000:
                for x, y in zip(xs, ys):
                    ax.annotate(f"{y:.1f}%", (x, y), ha="center", va="bottom", fontsize=7.5, color=INK,
                                xytext=(0, 5), textcoords="offset points")
        ax.set_xticks([1, 5, 10, 20])
        ax.set_xlabel("requests per user", fontsize=9, color=INK2)
        ax.set_ylim(-5, 105)
        style_axes(ax, "reduction (%)", title)
    finish(fig, axes, "traffic_a_reduction.png",
           "Scenario A: reduction from Legacy to Improved (Caffeine + atomic UPDATE)",
           "(legacy - improved) / legacy x 100, computed from medians. Concurrent requests per user.")


def graph_traffic_b(summary):
    if not summary:
        return
    configs = list(CONFIG_STYLE)
    fig, axes = plt.subplots(2, 2, figsize=(12, 7.6))
    for row, (metric, ylabel) in enumerate((("capacity_selects", "capacity-check SELECTs"),
                                            ("sql_total", "SQL statements executed"))):
        for col, (reqs, mode, label) in enumerate(((1, "seq", "no duplicates (1 req/user)"),
                                                   (5, "concurrent", "with duplicates (5 concurrent req/user)"))):
            ax = axes[row][col]
            grouped_bars(ax, [100, 500, 1000], configs,
                         lambda c, s, r=reqs, m=mode: (find(summary, users=c, reqs_per_user=r, mode=m, config=s)
                                                       or {}).get(metric),
                         CONFIG_STYLE, ylabel, f"{label}")
            ax.set_xticklabels([f"{u} users" for u in (100, 500, 1000)])
    finish(fig, list(axes[0]), "traffic_b_closed_course.png",
           "Scenario B (course already full 100/100, 3 WAS): capacity-check SELECTs and SQL statements", NOTE)


def graph_oversell(summary):
    if not summary:
        return
    strategies = list(STRATEGY_STYLE)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4))
    for ax, was in zip(axes, (1, 3)):
        grouped_bars(ax, [100, 500, 1000], strategies,
                     lambda c, s, w=was: (find(summary, was=w, users=c, strategy=s) or {}).get("oversold_rows"),
                     STRATEGY_STYLE, "enrollment rows beyond capacity", f"{was} WAS")
        ax.set_xticklabels([f"{u} users" for u in (100, 500, 1000)])
    finish(fig, axes, "oversell.png",
           "Oversell test (capacity 100, one request per distinct user): rows created beyond capacity", NOTE)


def graph_perf(summaries):
    strategies = list(STRATEGY_STYLE)
    suites = [(n, t) for n, t in (("perf", "20 courses"), ("perf_hot", "1 hot course")) if summaries.get(n)]
    if not suites:
        return
    for metric, ylabel, fname, title in (
        ("tps_success", "successful enrollments / s", "perf_tps.png", "Sustained load: successful TPS"),
        ("lat_p95_ms", "p95 response time (ms)", "perf_p95.png", "Sustained load: p95 response time"),
        ("db_lock_wait_total_ms", "InnoDB row lock wait, summed over waiters (ms)", "perf_lock_wait.png",
         "Sustained load: total InnoDB row lock wait time"),
        ("system_errors", "system errors (requests)", "perf_errors.png",
         "Sustained load: system errors (retry exhausted, deadlock, other)"),
    ):
        fig, axes = plt.subplots(1, len(suites), figsize=(5.5 * len(suites), 4.4), squeeze=False)
        for ax, (name, label) in zip(axes[0], suites):
            grouped_bars(ax, [1, 3], strategies,
                         lambda c, s, n=name: (find(summaries[n], was=c, strategy=s) or {}).get(metric),
                         STRATEGY_STYLE, ylabel, label)
            ax.set_xticklabels(["1 WAS", "3 WAS"])
        finish(fig, list(axes[0]), fname, title + " (closed model, fixed VUs, capacity never reached)", NOTE)

    # 응답시간 분포: 방식별 p50 / p95 / p99
    fig, axes = plt.subplots(1, len(suites) * 2, figsize=(5.2 * len(suites) * 2, 4.4), squeeze=False)
    panels = [(n, lab, w) for n, lab in suites for w in (1, 3)]
    for ax, (name, label, was) in zip(axes[0], panels):
        grouped_bars(ax, ["lat_p50_ms", "lat_p95_ms", "lat_p99_ms"], strategies,
                     lambda c, s, n=name, w=was: (find(summaries[n], was=w, strategy=s) or {}).get(c),
                     STRATEGY_STYLE, "response time (ms)", f"{label}, {was} WAS")
        ax.set_xticklabels(["p50", "p95", "p99"])
    finish(fig, list(axes[0]), "perf_latency.png", "Sustained load: response time percentiles", NOTE)


def graph_perf_closed(summary):
    if not summary:
        return
    configs = list(CONFIG_STYLE)
    panels = (("tps_total", "requests answered / s"), ("lat_p95_ms", "p95 response time (ms)"),
              ("db_access_requests", "requests that reached the DB"),
              ("db_lock_wait_total_ms", "InnoDB row lock wait, summed (ms)"))
    fig, axes = plt.subplots(1, 4, figsize=(17, 4.4))
    for ax, (metric, ylabel) in zip(axes, panels):
        grouped_bars(ax, ["3 WAS"], configs,
                     lambda c, s, m=metric: (find(summary, config=s) or {}).get(m),
                     CONFIG_STYLE, ylabel, ylabel)
    finish(fig, list(axes), "perf_closed.png",
           "Sustained load on a course that is already full (100 VUs, 20 s): effect of the closed-course cache",
           NOTE + " All responses are rejections (course full).")


def main():
    os.makedirs(SUMMARY, exist_ok=True)
    os.makedirs(GRAPHS, exist_ok=True)
    summaries = {}
    for suite in ("traffic_a", "traffic_b", "oversell", "dup_strategy", "perf", "perf_hot", "perf_closed",
                  "rate", "rate_hot", "cap50_burst", "cap50_rate", "traffic_cap50", "traffic_cap50_rate"):
        summaries[suite] = summarize(load(suite))
        write_summary(suite, summaries[suite])
    write_reduction("traffic_a", summaries["traffic_a"])
    write_reduction("traffic_b", summaries["traffic_b"])
    graph_traffic_a(summaries["traffic_a"])
    graph_traffic_b(summaries["traffic_b"])
    graph_oversell(summaries["oversell"])
    graph_perf(summaries)
    graph_perf_closed(summaries["perf_closed"])


if __name__ == "__main__":
    main()
