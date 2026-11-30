package com.example.enroll.metrics;

import net.ttddyy.dsproxy.ExecutionInfo;
import net.ttddyy.dsproxy.QueryInfo;
import net.ttddyy.dsproxy.listener.QueryExecutionListener;

import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** 수강신청 요청 스레드에서 실행된 SQL 을 주석 태그 기준으로 유형별 집계한다. */
public class SqlCountingListener implements QueryExecutionListener {
    private static final Pattern TAG = Pattern.compile("^\\s*/\\*\\s*(\\w+)\\s*\\*/");
    private final BenchMetrics metrics;

    public SqlCountingListener(BenchMetrics metrics) { this.metrics = metrics; }

    @Override
    public void beforeQuery(ExecutionInfo execInfo, List<QueryInfo> queryInfoList) { }

    @Override
    public void afterQuery(ExecutionInfo execInfo, List<QueryInfo> queryInfoList) {
        if (RequestContext.current() == null) {
            return;
        }
        for (QueryInfo q : queryInfoList) {
            Matcher m = TAG.matcher(q.getQuery());
            metrics.sql(m.find() ? m.group(1) : "other");
        }
    }
}
