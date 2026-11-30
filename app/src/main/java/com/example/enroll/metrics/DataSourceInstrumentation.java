package com.example.enroll.metrics;

import com.zaxxer.hikari.HikariDataSource;
import io.micrometer.core.instrument.MeterRegistry;
import net.ttddyy.dsproxy.support.ProxyDataSourceBuilder;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.config.BeanPostProcessor;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/** HikariDataSource 를 측정용 프록시(커넥션 획득 계측 + 쿼리 실행 집계)로 감싼다. */
@Configuration
public class DataSourceInstrumentation {

    public static class PoolSamplerHolder {
        private volatile PoolSampler sampler;
        public PoolSampler get() { return sampler; }
    }

    @Bean
    public PoolSamplerHolder poolSamplerHolder() { return new PoolSamplerHolder(); }

    @Bean
    public static BeanPostProcessor dataSourceWrapper(ObjectProvider<BenchMetrics> metrics,
                                                      ObjectProvider<MeterRegistry> registry,
                                                      ObjectProvider<PoolSamplerHolder> holder) {
        return new BeanPostProcessor() {
            @Override
            public Object postProcessAfterInitialization(Object bean, String beanName) {
                if (bean instanceof HikariDataSource hikari) {
                    BenchMetrics m = metrics.getObject();
                    holder.getObject().sampler = new PoolSampler(hikari, registry.getObject());
                    return ProxyDataSourceBuilder.create(new MeteredDataSource(hikari, m))
                            .name("enroll-ds")
                            .listener(new SqlCountingListener(m))
                            .build();
                }
                return bean;
            }
        };
    }
}
