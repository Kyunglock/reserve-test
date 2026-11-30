package com.example.enroll.domain;

/** 수강신청 처리 결과. business=true 는 예상된 비즈니스 응답, false 는 시스템 오류로 분류한다. */
public enum EnrollResult {
    SUCCESS(200, true),
    FULL(409, true),               // DB에서 정원 마감 확인
    FULL_CACHED(409, true),        // Caffeine 마감 캐시로 DB 접근 없이 거절
    DUPLICATE(409, true),          // DB에서 중복 확인 (SELECT 또는 유니크 제약 위반)
    DUPLICATE_BLOCKED(409, true),  // Caffeine 중복 요청 캐시로 DB 접근 없이 거절
    RETRY_EXHAUSTED(503, false),   // 낙관적 락 재시도 소진
    DEADLOCK(500, false),
    LOCK_TIMEOUT(500, false),
    ERROR(500, false);

    private final int httpStatus;
    private final boolean business;

    EnrollResult(int httpStatus, boolean business) {
        this.httpStatus = httpStatus;
        this.business = business;
    }

    public int httpStatus() { return httpStatus; }
    public boolean isBusiness() { return business; }
}
