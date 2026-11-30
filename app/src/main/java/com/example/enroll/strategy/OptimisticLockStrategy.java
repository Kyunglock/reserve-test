package com.example.enroll.strategy;

import com.example.enroll.config.BenchProperties;
import com.example.enroll.domain.Course;
import com.example.enroll.domain.EnrollMapper;
import com.example.enroll.domain.EnrollResult;
import com.example.enroll.metrics.BenchMetrics;
import org.springframework.stereotype.Component;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * 방식 C: version 컬럼 기반 낙관적 락.
 * REPEATABLE READ 에서는 같은 트랜잭션 안의 재조회가 같은 스냅샷을 보므로 시도마다 새 트랜잭션을 연다.
 * 충돌 시 대기(backoff) 없이 즉시 재시도하며, 최대 재시도 횟수를 넘으면 RETRY_EXHAUSTED 를 반환한다.
 */
@Component
public class OptimisticLockStrategy implements EnrollStrategy {
    private final EnrollMapper mapper;
    private final TransactionTemplate tx;
    private final BenchMetrics metrics;
    private final int maxRetries;

    public OptimisticLockStrategy(EnrollMapper mapper, PlatformTransactionManager tm,
                                  BenchMetrics metrics, BenchProperties props) {
        this.mapper = mapper;
        this.tx = new TransactionTemplate(tm);
        this.metrics = metrics;
        this.maxRetries = props.optimisticMaxRetries();
    }

    @Override public StrategyType type() { return StrategyType.OPTIMISTIC; }

    @Override
    public EnrollResult enroll(long studentId, long courseId, boolean dbDuplicateCheck) {
        for (int attempt = 0; attempt <= maxRetries; attempt++) {
            if (attempt > 0) {
                metrics.optimisticRetry();
            }
            EnrollResult result = tx.execute(status -> attempt(studentId, courseId, dbDuplicateCheck));
            if (result != null) {
                return result;
            }
            metrics.optimisticConflict();
        }
        metrics.optimisticExhausted();
        return EnrollResult.RETRY_EXHAUSTED;
    }

    /** @return 처리 결과. 버전 충돌이면 null. */
    private EnrollResult attempt(long studentId, long courseId, boolean dbDuplicateCheck) {
        if (dbDuplicateCheck && mapper.countEnrollment(studentId, courseId) > 0) {
            return EnrollResult.DUPLICATE;
        }
        Course course = mapper.findCourse(courseId);
        if (course.isFull()) {
            return EnrollResult.FULL;
        }
        if (mapper.increaseCountIfVersion(courseId, course.version()) == 0) {
            return null;
        }
        mapper.insertEnrollment(studentId, courseId);
        return EnrollResult.SUCCESS;
    }
}
