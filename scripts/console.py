#!/usr/bin/env python3
"""수강신청 테스트 콘솔.

브라우저에서 조건(동시성 방식, 트래픽 처리, 사용자 수 등)을 골라 버스트 테스트 1회를 실행하고 결과를 본다.
실행은 bench.py 와 같은 절차(DB 초기화 → 방식 전환 → k6 부하 → 지표 수집 → 정합성 검증)를 따른다.

    docker compose up -d
    python3 scripts/console.py          # http://127.0.0.1:8000

전체 측정(bench.py)이 돌고 있을 때는 사용하지 않는다. 실행할 때마다 수강신청 데이터를 초기화한다.
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench  # noqa: E402

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "console.html")
RUN_LOCK = threading.Lock()
TRAFFIC = ["LEGACY", "CAFFEINE", "OFF"]


def to_int(body, name, lo, hi):
    v = int(body.get(name))
    if not lo <= v <= hi:
        raise ValueError(f"{name}: {lo}~{hi} 범위여야 합니다")
    return v


def run(body):
    strategy, traffic, mode = body.get("strategy"), body.get("traffic"), body.get("mode")
    if strategy not in bench.STRATEGIES or traffic not in TRAFFIC or mode not in ("seq", "concurrent"):
        raise ValueError("strategy, traffic, mode 값이 올바르지 않습니다")
    was = to_int(body, "was", 1, 3)
    if was == 2:
        raise ValueError("was: 1 또는 3 이어야 합니다")
    capacity = to_int(body, "capacity", 1, 1_000_000)
    key = {"suite": "console", "rep": 0, "was": was, "config": "console", "strategy": strategy,
           "traffic": traffic, "users": to_int(body, "users", 1, 2000),
           "reqs_per_user": to_int(body, "reqs_per_user", 1, 50), "mode": mode}
    return bench.burst_once(key, capacity=capacity, prefill=to_int(body, "prefill", 0, capacity),
                            late_users=to_int(body, "late_users", 0, 500))


class Handler(BaseHTTPRequestHandler):
    def send(self, status, content_type, payload):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path != "/":
            return self.send(404, "text/plain", b"not found")
        with open(PAGE, "rb") as f:
            self.send(200, "text/html; charset=utf-8", f.read())

    def do_POST(self):
        if self.path != "/api/run":
            return self.send(404, "text/plain", b"not found")
        if not RUN_LOCK.acquire(blocking=False):
            return self.send(409, "application/json", json.dumps({"error": "다른 실행이 진행 중입니다"}).encode())
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            self.send(200, "application/json", json.dumps(run(body)).encode())
        except (ValueError, TypeError) as e:
            self.send(400, "application/json", json.dumps({"error": str(e)}).encode())
        except Exception as e:  # 스택이 떠 있지 않은 경우 등
            self.send(500, "application/json", json.dumps({"error": f"{type(e).__name__}: {e}"}).encode())
        finally:
            RUN_LOCK.release()

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    port = int(os.environ.get("CONSOLE_PORT", "8000"))
    os.makedirs(bench.TMP_DIR, exist_ok=True)
    print(f"수강신청 테스트 콘솔: http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
