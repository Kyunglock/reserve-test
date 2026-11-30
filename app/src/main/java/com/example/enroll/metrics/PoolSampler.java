package com.example.enroll.metrics;

import com.zaxxer.hikari.HikariDataSource;
import com.zaxxer.hikari.HikariPoolMXBean;
import io.micrometer.core.instrument.FunctionCounter;
import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;

import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

/**
 * HikariCP 사용 중 커넥션 수와 대기 스레드 수를 10ms 주기로 샘플링한다.
 * 수 초 길이의 버스트 테스트에서는 Prometheus 스크레이프 주기(1s)가 너무 성겨 평균·최대를 놓치기 때문이다.
 */
public class PoolSampler {
    private final HikariDataSource hikari;
    private final AtomicLong samples = new AtomicLong();
    private final AtomicLong activeSum = new AtomicLong();
    private final AtomicLong activeMax = new AtomicLong();
    private final AtomicLong pendingMax = new AtomicLong();

    public PoolSampler(HikariDataSource hikari, MeterRegistry registry) {
        this.hikari = hikari;
        FunctionCounter.builder("enroll.pool.samples", samples, AtomicLong::get).register(registry);
        FunctionCounter.builder("enroll.pool.active.sum", activeSum, AtomicLong::get).register(registry);
        Gauge.builder("enroll.pool.active.max", activeMax, AtomicLong::get).register(registry);
        Gauge.builder("enroll.pool.pending.max", pendingMax, AtomicLong::get).register(registry);
        ScheduledExecutorService ex = Executors.newSingleThreadScheduledExecutor(r -> {
            Thread t = new Thread(r, "pool-sampler");
            t.setDaemon(true);
            return t;
        });
        ex.scheduleAtFixedRate(this::sample, 1000, 10, TimeUnit.MILLISECONDS);
    }

    private void sample() {
        HikariPoolMXBean pool = hikari.getHikariPoolMXBean();
        if (pool == null) {
            return;
        }
        int active = pool.getActiveConnections();
        samples.incrementAndGet();
        activeSum.addAndGet(active);
        activeMax.accumulateAndGet(active, Math::max);
        pendingMax.accumulateAndGet(pool.getThreadsAwaitingConnection(), Math::max);
    }

    public void resetMax() {
        activeMax.set(0);
        pendingMax.set(0);
    }
}
