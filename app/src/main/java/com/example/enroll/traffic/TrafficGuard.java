package com.example.enroll.traffic;

import com.example.enroll.config.BenchProperties;
import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import org.springframework.stereotype.Component;

import java.time.Duration;

/** Caffeine 로컬 캐시 기반 중복 요청 차단 및 마감 강좌 캐시. WAS 인스턴스마다 독립적으로 존재한다. */
@Component
public class TrafficGuard {
    private record RequestKey(long studentId, long courseId) { }

    private final Cache<RequestKey, Boolean> inFlightOrDone;
    private final Cache<Long, Boolean> closedCourses;

    public TrafficGuard(BenchProperties props) {
        this.inFlightOrDone = Caffeine.newBuilder()
                .expireAfterWrite(Duration.ofSeconds(props.dedupeTtlSeconds()))
                .maximumSize(1_000_000)
                .build();
        this.closedCourses = Caffeine.newBuilder()
                .expireAfterWrite(Duration.ofSeconds(props.closedTtlSeconds()))
                .maximumSize(100_000)
                .build();
    }

    public boolean isClosed(long courseId) {
        return closedCourses.getIfPresent(courseId) != null;
    }

    public void markClosed(long courseId) {
        closedCourses.put(courseId, Boolean.TRUE);
    }

    /** @return 이 (학생, 강좌) 요청이 처음이면 true, 이미 처리 중이거나 처리된 요청이면 false */
    public boolean tryAcquire(long studentId, long courseId) {
        return inFlightOrDone.asMap().putIfAbsent(new RequestKey(studentId, courseId), Boolean.TRUE) == null;
    }

    /** 시스템 오류로 끝난 요청은 재시도할 수 있도록 키를 제거한다. */
    public void release(long studentId, long courseId) {
        inFlightOrDone.invalidate(new RequestKey(studentId, courseId));
    }

    public void clear() {
        inFlightOrDone.invalidateAll();
        closedCourses.invalidateAll();
    }
}
