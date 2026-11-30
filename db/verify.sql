-- 정합성 검증. 실행 스크립트가 매 실행 후 같은 질의로 결과를 기록한다.
SELECT c.id,
       c.capacity,
       c.enrolled_count,
       COALESCE(e.cnt, 0)                              AS actual_rows,
       GREATEST(COALESCE(e.cnt, 0) - c.capacity, 0)    AS oversold_rows,
       GREATEST(c.enrolled_count - c.capacity, 0)      AS oversold_counter,
       ABS(c.enrolled_count - COALESCE(e.cnt, 0))      AS count_mismatch
FROM course c
LEFT JOIN (SELECT course_id, COUNT(*) cnt FROM enrollment GROUP BY course_id) e ON e.course_id = c.id
ORDER BY c.id;

-- 중복 수강신청 행 수 (동일 학생·강좌 2건 이상)
SELECT COALESCE(SUM(cnt - 1), 0) AS duplicate_rows
FROM (SELECT COUNT(*) cnt FROM enrollment GROUP BY student_id, course_id HAVING COUNT(*) > 1) d;
