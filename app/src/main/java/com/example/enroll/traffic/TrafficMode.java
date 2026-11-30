package com.example.enroll.traffic;

/**
 * LEGACY   : 캐시 없음. 요청마다 DB 에서 중복 신청 여부를 SELECT 로 확인한다.
 * CAFFEINE : Caffeine 로컬 캐시로 중복 요청과 마감 강좌 요청을 DB 접근 전에 거절한다.
 * OFF      : 사전 확인 없음. 동시성 제어 방식만 분리해 측정할 때 사용한다.
 */
public enum TrafficMode { LEGACY, CAFFEINE, OFF }
