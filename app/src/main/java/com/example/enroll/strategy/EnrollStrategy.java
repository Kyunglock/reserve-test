package com.example.enroll.strategy;

import com.example.enroll.domain.EnrollResult;

public interface EnrollStrategy {
    StrategyType type();

    /**
     * @param dbDuplicateCheck true 면 트랜잭션 안에서 중복 신청 여부를 SELECT 로 먼저 확인한다(기존 트래픽 처리 방식).
     *                         false 면 유니크 제약 위반(DuplicateKeyException)만이 중복을 걸러낸다.
     */
    EnrollResult enroll(long studentId, long courseId, boolean dbDuplicateCheck);
}
