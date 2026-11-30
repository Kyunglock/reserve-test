package com.example.enroll.metrics;

import com.example.enroll.domain.EnrollResult;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.FunctionCounter;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.stereotype.Component;

import java.util.EnumMap;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.LongAdder;

/** 수강신청 요청에 한정한 측정 지표. 모두 Micrometer 로 등록되어 /actuator/prometheus 로 노출된다. */
@Component
public class BenchMetrics {
    private final MeterRegistry registry;
    private final Map<EnrollResult, Counter> results = new EnumMap<>(EnrollResult.class);
    private final Map<String, Counter> sqlByType = new ConcurrentHashMap<>();
    private final Counter dbAccessRequests;
    private final Counter optimisticConflicts;
    private final Counter optimisticRetries;
    private final Counter optimisticExhausted;
    private final LongAdder acquireCount = new LongAdder();
    private final LongAdder acquireNanos = new LongAdder();
    private final AtomicLong acquireMaxNanos = new AtomicLong();

    public BenchMetrics(MeterRegistry registry) {
        this.registry = registry;
        for (EnrollResult r : EnrollResult.values()) {
            results.put(r, Counter.builder("enroll.requests").tag("result", r.name()).register(registry));
        }
        dbAccessRequests = Counter.builder("enroll.db.access.requests")
                .description("DB 커넥션을 한 번 이상 획득한 수강신청 요청 수").register(registry);
        optimisticConflicts = Counter.builder("enroll.optimistic.conflicts").register(registry);
        optimisticRetries = Counter.builder("enroll.optimistic.retries").register(registry);
        optimisticExhausted = Counter.builder("enroll.optimistic.exhausted").register(registry);
        FunctionCounter.builder("enroll.connection.acquire.count", acquireCount, LongAdder::sum).register(registry);
        FunctionCounter.builder("enroll.connection.acquire.nanos", acquireNanos, LongAdder::sum).register(registry);
        Gauge.builder("enroll.connection.acquire.max.nanos", acquireMaxNanos, AtomicLong::get).register(registry);
    }

    public void result(EnrollResult r) { results.get(r).increment(); }
    public void dbAccessRequest() { dbAccessRequests.increment(); }
    public void optimisticConflict() { optimisticConflicts.increment(); }
    public void optimisticRetry() { optimisticRetries.increment(); }
    public void optimisticExhausted() { optimisticExhausted.increment(); }

    public void sql(String type) {
        sqlByType.computeIfAbsent(type,
                t -> Counter.builder("enroll.sql").tag("type", t).register(registry)).increment();
    }

    public void connectionAcquired(long nanos) {
        acquireCount.increment();
        acquireNanos.add(nanos);
        acquireMaxNanos.accumulateAndGet(nanos, Math::max);
    }

    /** 실행(run) 단위 최댓값 초기화. 누적 카운터는 전후 차분으로 계산하므로 초기화하지 않는다. */
    public void resetMax() { acquireMaxNanos.set(0); }
}
