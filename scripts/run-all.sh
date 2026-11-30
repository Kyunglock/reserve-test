#!/usr/bin/env bash
# 전체 자동 실행: 빌드 → 스택 기동 → 환경 기록 → 예열 → 전체 스위트 측정 → 집계·그래프.
# 일부 스위트만 실행: scripts/run-all.sh oversell perf
# 중단되었다면 다시 실행하면 results/raw/*.csv 에 없는 실행부터 이어서 진행한다.
set -euo pipefail
cd "$(dirname "$0")/.."

python3 -c "import pymysql, matplotlib" 2>/dev/null || pip install -q -r scripts/requirements.txt

scripts/build.sh
docker compose up -d --build

echo "waiting for HikariCP pools to fill..."
for i in $(seq 1 120); do
  ready=0
  for p in 18091 18092 18093; do
    idle=$(curl -fs "http://127.0.0.1:$p/actuator/prometheus" 2>/dev/null | awk '/^hikaricp_connections_idle/ {print int($2)}')
    min=$(curl -fs "http://127.0.0.1:$p/actuator/prometheus" 2>/dev/null | awk '/^hikaricp_connections_min/ {print int($2)}')
    [ -n "${idle:-}" ] && [ "${idle:-0}" -ge "${min:-1}" ] && ready=$((ready + 1))
  done
  curl -fs -o /dev/null "http://127.0.0.1:18080/actuator/health" && [ "$ready" -eq 3 ] && break
  sleep 2
done

scripts/env_info.sh
python3 scripts/bench.py "$@"
python3 scripts/analyze.py
echo "done. see results/summary/, results/graphs/, docs/REPORT.md"
