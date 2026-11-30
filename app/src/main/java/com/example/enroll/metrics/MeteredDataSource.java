package com.example.enroll.metrics;

import org.springframework.jdbc.datasource.DelegatingDataSource;

import javax.sql.DataSource;
import java.sql.Connection;
import java.sql.SQLException;

/** 수강신청 요청의 커넥션 획득 횟수와 획득 대기시간을 나노초 단위로 측정한다. */
public class MeteredDataSource extends DelegatingDataSource {
    private final BenchMetrics metrics;

    public MeteredDataSource(DataSource target, BenchMetrics metrics) {
        super(target);
        this.metrics = metrics;
    }

    @Override
    public Connection getConnection() throws SQLException {
        RequestContext ctx = RequestContext.current();
        if (ctx == null) {
            return super.getConnection();
        }
        long start = System.nanoTime();
        try {
            return super.getConnection();
        } finally {
            metrics.connectionAcquired(System.nanoTime() - start);
            ctx.markDbTouched();
        }
    }
}
