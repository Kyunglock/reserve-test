-- 매 실행 전 초기화. 실행 스크립트(scripts/bench.py)가 같은 문장을 수행한다.
-- 수동 실행: docker compose exec -T mysql mysql -uenroll -penroll enroll < db/reset.sql
TRUNCATE TABLE enrollment;
UPDATE course SET enrolled_count = 0, version = 0;
UPDATE course SET capacity = 100 WHERE id = 1;
