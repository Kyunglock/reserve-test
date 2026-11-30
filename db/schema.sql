-- 수강신청 벤치마크 스키마 (재현용: 실제 운영 스키마가 아님)
CREATE TABLE IF NOT EXISTS course (
    id             BIGINT       NOT NULL PRIMARY KEY,
    name           VARCHAR(100) NOT NULL,
    capacity       INT          NOT NULL,
    enrolled_count INT          NOT NULL DEFAULT 0,
    version        BIGINT       NOT NULL DEFAULT 0   -- 방식 C(낙관적 락) 비교용
) ENGINE = InnoDB;

CREATE TABLE IF NOT EXISTS enrollment (
    id         BIGINT      NOT NULL AUTO_INCREMENT PRIMARY KEY,
    student_id BIGINT      NOT NULL,
    course_id  BIGINT      NOT NULL,
    created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    UNIQUE KEY uk_student_course (student_id, course_id),
    KEY idx_course (course_id)
) ENGINE = InnoDB;
