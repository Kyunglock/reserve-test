#!/usr/bin/env bash
# DB 커넥션 풀 "합계"를 고정하고 다시 측정한다. 기본 합계 20.
#   WAS 3대 구성: 풀을 7 / 7 / 6 으로 나눠 기동하고 WAS 3대 조건만 측정
#   WAS 1대 구성: was1 의 풀을 20 으로 기동하고 WAS 1대 조건만 측정
# 결과는 results/raw_pool20total/ 에 저장한다. 사용: scripts/run-pool-total.sh [스위트...]
set -euo pipefail
cd "$(dirname "$0")/.."
TOTAL=${POOL_TOTAL:-20}
export RESULTS_SUFFIX=${RESULTS_SUFFIX:-_pool${TOTAL}total}
SUITES=("$@")
[ ${#SUITES[@]} -eq 0 ] && SUITES=(rollback oversell dup_strategy perf perf_hot perf_closed)

start() {   # start <was1 풀> <was2 풀> <was3 풀>
  HIKARI_MAX_POOL_WAS1=$1 HIKARI_MAX_POOL_WAS2=$2 HIKARI_MAX_POOL_WAS3=$3 docker compose up -d
  for i in $(seq 1 90); do
    ok=0; n=1
    for want in "$1" "$2" "$3"; do
      got=$(curl -fs "http://127.0.0.1:1809$n/actuator/prometheus" 2>/dev/null | awk '/^hikaricp_connections_idle/ {print int($2)}')
      [ "${got:-0}" -ge "$want" ] && ok=$((ok + 1)); n=$((n + 1))
    done
    curl -fs -o /dev/null http://127.0.0.1:18080/actuator/health && [ "$ok" -eq 3 ] && return 0
    sleep 2
  done
  echo "stack did not become ready" >&2; exit 1
}

a=$(( (TOTAL + 2) / 3 )); b=$(( (TOTAL + 1) / 3 )); c=$(( TOTAL / 3 ))
echo "== 3 WAS: pools $a / $b / $c (total $TOTAL)"
start "$a" "$b" "$c"
mkdir -p "results/raw$RESULTS_SUFFIX"
docker compose exec -T mysql mysql -uroot -proot -N -e "show status like 'Threads_connected'" 2>/dev/null | tee "results/raw$RESULTS_SUFFIX/db_connections_3was.txt"
ONLY_WAS=3 python3 scripts/bench.py "${SUITES[@]}"

echo "== 1 WAS: pool $TOTAL on was1"
start "$TOTAL" "$b" "$c"
docker compose exec -T mysql mysql -uroot -proot -N -e "show status like 'Threads_connected'" 2>/dev/null | tee "results/raw$RESULTS_SUFFIX/db_connections_1was.txt"
ONLY_WAS=1 python3 scripts/bench.py $(for s in "${SUITES[@]}"; do case $s in oversell|perf|perf_hot) echo "$s";; esac; done)

python3 scripts/analyze.py
