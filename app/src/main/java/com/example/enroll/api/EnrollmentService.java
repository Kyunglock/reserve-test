package com.example.enroll.api;

import com.example.enroll.config.RuntimeConfig;
import com.example.enroll.domain.EnrollResult;
import com.example.enroll.strategy.EnrollStrategy;
import com.example.enroll.strategy.StrategyType;
import com.example.enroll.traffic.TrafficGuard;
import com.example.enroll.traffic.TrafficMode;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.dao.CannotAcquireLockException;
import org.springframework.dao.DeadlockLoserDataAccessException;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.dao.PessimisticLockingFailureException;
import org.springframework.stereotype.Service;

import java.sql.SQLException;
import java.util.EnumMap;
import java.util.List;
import java.util.Map;

@Service
public class EnrollmentService {
    private static final Logger log = LoggerFactory.getLogger(EnrollmentService.class);
    private static final int MYSQL_DEADLOCK = 1213;
    private static final int MYSQL_LOCK_WAIT_TIMEOUT = 1205;

    private final Map<StrategyType, EnrollStrategy> strategies = new EnumMap<>(StrategyType.class);
    private final RuntimeConfig config;
    private final TrafficGuard guard;

    public EnrollmentService(List<EnrollStrategy> strategyList, RuntimeConfig config, TrafficGuard guard) {
        strategyList.forEach(s -> strategies.put(s.type(), s));
        this.config = config;
        this.guard = guard;
    }

    public EnrollResult enroll(long studentId, long courseId) {
        TrafficMode traffic = config.traffic();
        EnrollStrategy strategy = strategies.get(config.strategy());

        if (traffic != TrafficMode.CAFFEINE) {
            return execute(strategy, studentId, courseId, traffic == TrafficMode.LEGACY);
        }

        if (guard.isClosed(courseId)) {
            return EnrollResult.FULL_CACHED;
        }
        if (!guard.tryAcquire(studentId, courseId)) {
            return EnrollResult.DUPLICATE_BLOCKED;
        }
        EnrollResult result = execute(strategy, studentId, courseId, false);
        if (result == EnrollResult.FULL) {
            guard.markClosed(courseId);
        } else if (!result.isBusiness()) {
            guard.release(studentId, courseId);
        }
        return result;
    }

    private EnrollResult execute(EnrollStrategy strategy, long studentId, long courseId, boolean dbDuplicateCheck) {
        try {
            return strategy.enroll(studentId, courseId, dbDuplicateCheck);
        } catch (DuplicateKeyException e) {
            return EnrollResult.DUPLICATE;
        } catch (PessimisticLockingFailureException e) {
            return classifyLockFailure(e);
        } catch (RuntimeException e) {
            log.warn("enroll failed: student={} course={}", studentId, courseId, e);
            return EnrollResult.ERROR;
        }
    }

    private EnrollResult classifyLockFailure(Exception e) {
        Throwable root = e;
        while (root.getCause() != null && !(root instanceof SQLException)) {
            root = root.getCause();
        }
        if (root instanceof SQLException sql) {
            if (sql.getErrorCode() == MYSQL_DEADLOCK) return EnrollResult.DEADLOCK;
            if (sql.getErrorCode() == MYSQL_LOCK_WAIT_TIMEOUT) return EnrollResult.LOCK_TIMEOUT;
        }
        log.warn("lock failure", e);
        return EnrollResult.ERROR;
    }
}
