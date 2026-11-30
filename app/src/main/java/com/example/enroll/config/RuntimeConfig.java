package com.example.enroll.config;

import com.example.enroll.strategy.StrategyType;
import com.example.enroll.traffic.TrafficMode;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.stereotype.Component;

/**
 * 실행 중 전환 가능한 비교 대상 설정.
 * JVM 을 재기동하지 않고 같은 프로세스·같은 커넥션 풀에서 방식을 바꿔 가며 측정하기 위한 테스트 전용 장치다.
 */
@Component
@EnableConfigurationProperties(BenchProperties.class)
public class RuntimeConfig {
    private volatile StrategyType strategy;
    private volatile TrafficMode traffic;

    public RuntimeConfig(BenchProperties props) {
        this.strategy = StrategyType.valueOf(props.strategy());
        this.traffic = TrafficMode.valueOf(props.traffic());
    }

    public StrategyType strategy() { return strategy; }
    public TrafficMode traffic() { return traffic; }
    public void set(StrategyType strategy, TrafficMode traffic) {
        this.strategy = strategy;
        this.traffic = traffic;
    }
}
