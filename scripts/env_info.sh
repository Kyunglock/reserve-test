#!/usr/bin/env bash
# 테스트 환경의 하드웨어·소프트웨어 버전을 results/environment.txt 에 기록한다.
set -uo pipefail
cd "$(dirname "$0")/.."
out=results/environment.txt
mkdir -p results
{
  echo "recorded_at: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "== host"
  echo "kernel: $(uname -srm)"
  echo "cpu_model: $(grep -m1 'model name' /proc/cpuinfo 2>/dev/null | cut -d: -f2- | xargs)"
  echo "cpu_cores: $(nproc 2>/dev/null)"
  echo "memory_total: $(awk '/MemTotal/ {printf "%.1f GiB", $2/1048576}' /proc/meminfo 2>/dev/null)"
  echo "nofile_limit: $(ulimit -n)"
  echo "== software"
  echo "docker: $(docker version --format '{{.Server.Version}}' 2>/dev/null)"
  echo "docker_compose: $(docker compose version --short 2>/dev/null)"
  echo "mysql: $(docker compose exec -T mysql mysql -uroot -proot -N -e 'select version()' 2>/dev/null)"
  echo "java: $(docker compose exec -T was1 java -version 2>&1 | head -1)"
  echo "spring_boot: $(grep -A1 'spring-boot-starter-parent' app/pom.xml | grep -o '<version>.*</version>' | sed 's/<[^>]*>//g')"
  echo "mybatis_spring_boot_starter: $(grep -A1 'mybatis-spring-boot-starter' app/pom.xml | grep -o '<version>.*</version>' | sed 's/<[^>]*>//g')"
  echo "haproxy: $(docker compose exec -T lb haproxy -v 2>/dev/null | head -1)"
  echo "k6: $(docker compose exec -T k6 k6 version 2>/dev/null)"
  echo "== container limits"
  for s in mysql was1 was2 was3 lb k6; do
    id=$(docker compose ps -q $s)
    echo "$s: $(docker inspect -f 'cpus={{.HostConfig.NanoCpus}} mem={{.HostConfig.Memory}}' "$id" 2>/dev/null)"
  done
  echo "== mysql settings"
  docker compose exec -T mysql mysql -uroot -proot -N -e "show variables where Variable_name in ('max_connections','innodb_buffer_pool_size','transaction_isolation','innodb_flush_log_at_trx_commit','sync_binlog','innodb_lock_wait_timeout','innodb_deadlock_detect')" 2>/dev/null
  echo "== was settings (was1)"
  docker compose exec -T was1 sh -c 'env | grep -E "HIKARI|OPTIMISTIC|TTL|JAVA_OPTS" | sort'
  echo "tomcat_threads_max: 200 (Spring Boot default)"
} > "$out"
cat "$out"
