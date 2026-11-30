package com.example.enroll.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties(prefix = "bench")
public record BenchProperties(String strategy, String traffic, int optimisticMaxRetries,
                              long dedupeTtlSeconds, long closedTtlSeconds) {
}
