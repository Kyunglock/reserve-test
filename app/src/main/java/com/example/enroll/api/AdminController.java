package com.example.enroll.api;

import com.example.enroll.config.RuntimeConfig;
import com.example.enroll.metrics.BenchMetrics;
import com.example.enroll.metrics.DataSourceInstrumentation.PoolSamplerHolder;
import com.example.enroll.strategy.StrategyType;
import com.example.enroll.traffic.TrafficGuard;
import com.example.enroll.traffic.TrafficMode;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

/** 벤치마크 실행 스크립트 전용 엔드포인트. LB 로는 노출하지 않고 WAS 포트로 직접 호출한다. */
@RestController
public class AdminController {
    private final RuntimeConfig config;
    private final TrafficGuard guard;
    private final BenchMetrics metrics;
    private final PoolSamplerHolder sampler;

    public AdminController(RuntimeConfig config, TrafficGuard guard, BenchMetrics metrics, PoolSamplerHolder sampler) {
        this.config = config;
        this.guard = guard;
        this.metrics = metrics;
        this.sampler = sampler;
    }

    @GetMapping("/admin/config")
    public Map<String, Object> get() {
        return Map.of("strategy", config.strategy().name(), "traffic", config.traffic().name());
    }

    /** 비교 대상 전환 + 캐시 비우기 + 실행 단위 최댓값 초기화. */
    @PostMapping("/admin/config")
    public Map<String, Object> set(@RequestParam StrategyType strategy, @RequestParam TrafficMode traffic) {
        config.set(strategy, traffic);
        guard.clear();
        metrics.resetMax();
        if (sampler.get() != null) {
            sampler.get().resetMax();
        }
        return get();
    }
}
