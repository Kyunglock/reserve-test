# 수강신청 트래픽 최적화 · 동시성 제어 성능 검증 환경

수강신청의 **기존 방식**과 **개선 방식**을 같은 조건에서 비교해, 트래픽 최적화 효과와 동시성 제어의 정확성·성능을 측정하는 재현 가능한 로컬 테스트 환경입니다.

> **이 저장소의 코드는 재현 구현입니다.**
> 원본 프로젝트 소스와 Git 이력을 확인할 수 없어, 프로젝트 담당자가 설명한 구성(아래 표)을 바탕으로 기존·개선 방식을 새로 구현했습니다.
> 측정값은 이 재현 환경의 수치이며, 실제 운영 시스템의 개선 효과를 측정한 것이 아닙니다.
> 실제 코드와의 차이는 [docs/REPORT.md](docs/REPORT.md)의 "재현 범위와 가정"에 정리했습니다.

측정 결과와 분석은 [docs/REPORT.md](docs/REPORT.md)에 있습니다.

## 구성

```
k6 ──► HAProxy ──┬─► WAS1 ─┐
                 ├─► WAS2 ─┼─► MySQL 8.0
                 └─► WAS3 ─┘
```

| 항목 | 값 | 출처 |
|---|---|---|
| Spring Boot / Java | 3.3.13 / 17 | 협의한 기본값 |
| DB | MySQL 8.0, REPEATABLE READ | 담당자 확인 |
| 데이터 접근 | MyBatis | 담당자 확인 |
| 중복 요청 차단 · 마감 강좌 캐시 | Caffeine 로컬 캐시 | 담당자 확인 |
| `(학생, 강좌)` 유니크 제약 | 있음 | 담당자 확인 |
| HikariCP 풀 크기 | WAS당 1,000 | 담당자 확인 |
| 인증 | 세션 | 담당자 확인 |
| 다중 WAS 세션 처리 | LB 스티키 세션(HAProxy 쿠키) | **가정** |
| Caffeine TTL | 중복 요청 10분, 마감 30초 | **가정** |
| 낙관적 락 | 재시도 3회, 대기 없음 | 비교용 구현(실제 미사용) |

컨테이너 자원 제한은 WAS 0.7 CPU / 1GB, MySQL 1.0 CPU / 3GB, HAProxy 0.3 CPU입니다. 모든 비교 대상이 같은 컨테이너에서 실행됩니다.

### 비교 대상

애플리케이션 이미지는 하나이며, 두 가지 스위치를 실행 중에 전환합니다(`POST /admin/config`).

**동시성 제어 방식** (`strategy`)

| 값 | 방식 | 트랜잭션 안의 SQL |
|---|---|---|
| `SELECT_UPDATE` | A. 조회 후 갱신, 동시성 제어 없음 | `SELECT` → 정원 확인 → `INSERT` → `UPDATE count+1` |
| `PESSIMISTIC` | B. 비관적 락 | `SELECT … FOR UPDATE` → 정원 확인 → `INSERT` → `UPDATE count+1` |
| `OPTIMISTIC` | C. 낙관적 락 | `SELECT` → 정원 확인 → `UPDATE … WHERE version=?` → `INSERT` (충돌 시 새 트랜잭션으로 재시도) |
| `ATOMIC` | D. 원자적 UPDATE | `UPDATE … WHERE enrolled_count < capacity` → 영향 행 수 확인 → `INSERT` |

**트래픽 처리 방식** (`traffic`)

| 값 | 동작 |
|---|---|
| `LEGACY` | 캐시 없음. 요청마다 DB에서 중복 신청 여부를 `SELECT`로 확인 |
| `CAFFEINE` | Caffeine 캐시로 중복 요청과 마감 강좌 요청을 DB 접근 전에 거절 |
| `OFF` | 사전 확인 없음. 동시성 방식만 분리해 측정할 때 사용 |

"기존"은 `LEGACY + SELECT_UPDATE`, "개선"은 `CAFFEINE + ATOMIC`입니다. 두 효과를 분리하기 위해 교차 조합(`LEGACY + ATOMIC`, `CAFFEINE + SELECT_UPDATE`)도 함께 측정합니다.

## 사전 준비

- Docker, Docker Compose v2
- Python 3.9 이상 (`pip install -r scripts/requirements.txt`)
- JDK 17 이상과 Maven (없으면 `scripts/build.sh`가 Maven 컨테이너로 빌드)
- 여유 자원: CPU 4코어, 메모리 8GB 이상 권장

이 환경은 `127.0.0.1`에만 포트를 열고 Compose 내부 네트워크의 DB만 사용합니다. 운영 DB나 운영 API로는 어떤 요청도 보내지 않습니다.

## 실행

### 전체 자동 실행

빌드, 기동, 환경 기록, 예열, 전체 측정, 집계와 그래프 생성을 한 번에 수행합니다. 이 저장소의 측정 환경에서는 약 2시간 걸렸습니다.

```bash
scripts/run-all.sh
```

일부 스위트만 실행하려면 이름을 넘깁니다.

```bash
scripts/run-all.sh oversell perf
```

중단되었다면 같은 명령을 다시 실행하면 됩니다. `results/raw/*.csv`에 이미 기록된 실행은 건너뜁니다. 처음부터 다시 측정하려면 `results/raw/*.csv`를 지우고 실행합니다.

### 단계별 실행

```bash
scripts/build.sh
```

```bash
docker compose up -d --build
```

```bash
scripts/env_info.sh
```

```bash
python3 scripts/bench.py
```

```bash
python3 scripts/analyze.py
```

`bench.py` 옵션과 환경 변수는 다음과 같습니다.

| 지정 | 의미 | 기본값 |
|---|---|---|
| `python3 scripts/bench.py <suite>…` | 실행할 스위트 선택 | 전체 |
| `--no-warmup` | 예열 생략 | 예열 수행 |
| `REPS` | 조건별 반복 횟수 | 5 |
| `PERF_VUS` / `PERF_DURATION` | 지속 부하의 가상 사용자 수 / 시간(초) | 100 / 20 |
| `K6_USER_PARALLELISM` | 동시 요청 모드에서 사용자 1명이 동시에 여는 요청 수 상한 | 8 |
| `K6_PORT_BUDGET` | 65초 동안 부하 발생기가 새로 여는 연결 수 상한(임시 포트 고갈 방지) | 18000 |

### 설정을 바꿔 다시 측정하기

풀 크기 같은 기동 설정을 바꿔 측정할 때는 결과가 섞이지 않도록 `RESULTS_SUFFIX`를 지정합니다. 아래는 WAS당 풀 20으로 측정하는 예입니다.

```bash
HIKARI_MAX_POOL=20 HIKARI_MIN_IDLE=20 docker compose up -d
```

```bash
RESULTS_SUFFIX=_pool20 python3 scripts/bench.py oversell dup_strategy perf perf_hot perf_closed
```

```bash
RESULTS_SUFFIX=_pool20 python3 scripts/analyze.py
```

WAS 전체 합계로 풀 크기를 고정하려면 `scripts/run-pool-total.sh`를 씁니다(기본 합계 20, WAS 3대 구성은 7/7/6으로 분배). 이 스크립트로 측정한 결과는 저장소에 포함되어 있지 않습니다.

### 스위트

| 스위트 | 내용 | 조건 |
|---|---|---|
| `rollback` | 등록 `INSERT` 실패 시 인원 증가가 롤백되는지 검증 | 방식 4종 |
| `oversell` | 정원 100, 서로 다른 사용자가 1회씩 동시 신청 후 50명 추가 신청 | 방식 4종 × 100/500/1,000명 × WAS 1/3대 |
| `dup_strategy` | 동일 사용자 중복 신청(캐시 없이 방식별) | 방식 4종, 100명 × 10회 동시 |
| `perf` | 지속 부하, 정원이 충분한 강좌 20개 | 방식 4종 × WAS 1/3대 |
| `perf_hot` | 지속 부하, 정원이 충분한 강좌 1개에 집중 | 방식 4종 × WAS 1/3대 |
| `perf_closed` | 지속 부하, 이미 마감된 강좌 1개에 집중(마감 캐시 효과) | 4개 조합, WAS 3대 |
| `rate`, `rate_hot` | 고정 도착률(기본 1,000 RPS, `RATE_RPS`로 변경). 이름을 지정해야 실행됨 | 방식 4종 × WAS 1/3대 |
| `cap50_burst`, `cap50_rate` | 정원 50 + 마감 캐시에서 비관적 락 vs 원자적 UPDATE(버스트 / 고정 도착률). 이름을 지정해야 실행됨 | 방식 2종 × WAS 1/3대 |
| `traffic_cap50` | 정원 50 강좌에 1,000명이 1인당 1·5·10·20건 동시 요청, 기존 vs 개선. 이름을 지정해야 실행됨. `LB_CPUS=1.0` 으로 스택을 띄우고 측정 | 2구성 × WAS 3대 |
| `traffic_cap50_rate` | 정원 50 강좌에 고정 도착률(기본 1,000 RPS), 기존 vs 개선. 이름을 지정해야 실행됨. `LB_CPUS=1.0` | 2구성 × WAS 3대 |
| `traffic_a` | 시나리오 A: 동일 사용자 중복 요청 | 4개 조합 × 100/500/1,000명 × 1/5/10/20회 × 순차/동시 |
| `traffic_b` | 시나리오 B: 이미 마감된 강좌(100/100)에 집중 요청 | 4개 조합 × 100/500/1,000명 × 중복 없음/포함 |

### 브라우저 테스트 콘솔

조건을 골라 버스트 테스트 1회를 실행하고 결과를 바로 보는 페이지입니다. 스택이 떠 있는 상태에서 실행합니다.

```bash
python3 scripts/console.py
```

`http://127.0.0.1:8000`을 엽니다. 포트는 `CONSOLE_PORT`로 바꿀 수 있습니다.

![테스트 콘솔](docs/console.png)

- 실행할 때마다 수강신청 데이터를 초기화합니다. 전체 측정(`bench.py`)이 도는 동안에는 사용하지 마세요.
- 무거운 조건을 연달아 실행하면 부하 발생기의 임시 포트 예산 때문에 다음 실행이 잠시 대기할 수 있습니다.

### 수동으로 요청 보내기

```bash
curl -c /tmp/cj -b /tmp/cj -X POST "http://127.0.0.1:18080/api/login?studentId=1"
```

```bash
curl -c /tmp/cj -b /tmp/cj -X POST "http://127.0.0.1:18080/api/enrollments?courseId=1"
```

비교 대상 전환은 WAS마다 직접 호출합니다(18091, 18092, 18093).

```bash
curl -X POST "http://127.0.0.1:18091/admin/config?strategy=ATOMIC&traffic=CAFFEINE"
```

DB 초기화와 정합성 확인은 다음과 같이 합니다.

```bash
docker compose exec -T mysql mysql -uenroll -penroll enroll < db/reset.sql
```

```bash
docker compose exec -T mysql mysql -uenroll -penroll enroll < db/verify.sql
```

## 결과 확인

| 경로 | 내용 |
|---|---|
| `results/raw/<suite>.csv` | 실행 1회당 1행의 원본 측정값 |
| `results/summary/<suite>_summary.csv` | 조건별 중앙값·표준편차·최솟값·최댓값 |
| `results/summary/traffic_{a,b}_reduction.csv` | 기존 대비 DB 접근 요청 수·SQL 실행 횟수·정원 확인 SELECT 감소율 |
| `results/graphs/*.png` | 비교 그래프 |
| `results/raw_pool20/`, `summary_pool20/`, `graphs_pool20/` | 풀 크기를 WAS당 20으로 줄여 다시 측정한 결과(보고서 11.2절) |
| `results/invalidated/` | 부하 발생기 문제로 무효 처리하고 재측정한 실행의 원본(보고서 8장 참고) |
| `results/environment.txt` | 측정 환경의 하드웨어·소프트웨어 버전과 설정 |
| `docs/REPORT.md` | 의사결정과 결과 분석 보고서 |

### 주요 측정 컬럼

| 컬럼 | 의미 | 수집 위치 |
|---|---|---|
| `http_requests` | 수강신청 HTTP 요청 수(로그인 제외) | k6 |
| `db_access_requests` | DB 커넥션을 한 번 이상 획득한 수강신청 요청 수 | Micrometer |
| `sql_total`, `sql_<유형>` | 애플리케이션이 실행한 SQL 문 수 | datasource-proxy → Micrometer |
| `capacity_selects` | 정원 확인 `SELECT` 실행 횟수(`FOR UPDATE` 포함) | 위와 같음 |
| `cache_blocked_duplicates` | Caffeine이 차단한 중복 요청 수 | k6 응답 코드 |
| `tps_total` / `tps_success` / `tps_failed` | 전체·성공·실패 처리량 | k6 |
| `lat_avg_ms`, `lat_p50/p95/p99_ms` | 수강신청 응답시간 | k6 |
| `conn_acquire_count` | 커넥션 획득 횟수 | Micrometer |
| `conn_wait_avg_ms` / `conn_wait_max_ms` | 커넥션 획득 대기시간 | Micrometer |
| `conn_active_avg` / `conn_active_max_per_was` | 사용 중 커넥션 수(10ms 샘플링) | HikariCP MXBean |
| `db_lock_waits`, `db_lock_wait_total_ms` | InnoDB 행 잠금 대기 횟수와 대기시간 합 | MySQL 상태 변수 |
| `optimistic_conflicts` / `_retries` / `_exhausted` | 낙관적 락 충돌·재시도·최종 실패 | Micrometer |
| `oversold_rows` | 정원을 넘겨 생성된 수강신청 행 수 | 실행 후 SQL 검증 |
| `duplicate_rows` | 같은 학생·강좌의 중복 행 수 | 실행 후 SQL 검증 |
| `count_mismatch_total` | 강좌 신청 인원과 실제 행 수의 차이 합 | 실행 후 SQL 검증 |
| `business_rejects` / `system_errors` | 예상된 비즈니스 거절 / 시스템 오류 | k6 응답 코드 |
| `db_com_*` | DB 서버가 집계한 문장 수(교차 검증용) | MySQL 상태 변수 |
| `cpu_<컨테이너>` | 실행 구간의 컨테이너 CPU 사용량(코어) | cgroup |

`db_access_requests`(요청 단위)와 `sql_total`(SQL 문 단위)은 서로 다른 지표입니다. `db_com_select`는 드라이버가 DML마다 보내는 세션 상태 조회까지 포함하므로 `sql_total`보다 큽니다.

### 메트릭 엔드포인트

각 WAS의 `http://127.0.0.1:1809{1,2,3}/actuator/prometheus`에서 `enroll_*`, `hikaricp_*` 지표를 볼 수 있습니다. 시계열로 관찰하려면 Prometheus를 함께 띄웁니다(`http://127.0.0.1:19090`).

```bash
docker compose --profile monitoring up -d
```

## 환경 종료

```bash
docker compose --profile monitoring down -v
```

## 파일 구조

```
├── docker-compose.yml
├── app/                    Spring Boot 테스트 애플리케이션
│   └── src/main/java/com/example/enroll/
│       ├── api/            컨트롤러, 서비스(트래픽 처리 → 동시성 방식 호출)
│       ├── strategy/       동시성 제어 방식 A~D
│       ├── traffic/        Caffeine 중복 요청 차단·마감 캐시
│       ├── metrics/        SQL 집계, 커넥션 계측, 풀 샘플링
│       ├── domain/         MyBatis 매퍼, 결과 코드
│       └── config/         실행 중 전환 설정
├── infra/                  HAProxy, MySQL, Prometheus 설정
├── db/                     스키마, 시드, 초기화, 정합성 검증 SQL
├── k6/                     burst.js(버스트), perf.js(지속 부하)
├── scripts/                build.sh, run-all.sh, bench.py, analyze.py, env_info.sh
├── results/                측정 결과(CSV, 그래프, 환경 기록)
└── docs/REPORT.md          분석 보고서
```
