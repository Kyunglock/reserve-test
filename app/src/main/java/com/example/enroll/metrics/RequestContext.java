package com.example.enroll.metrics;

/** 수강신청 요청 스레드에서만 SQL/커넥션 지표를 집계하기 위한 스레드 로컬 컨텍스트. */
public final class RequestContext {
    private static final ThreadLocal<RequestContext> CURRENT = new ThreadLocal<>();
    private boolean dbTouched;

    private RequestContext() { }

    public static RequestContext begin() {
        RequestContext ctx = new RequestContext();
        CURRENT.set(ctx);
        return ctx;
    }

    public static RequestContext current() { return CURRENT.get(); }
    public static void end() { CURRENT.remove(); }

    public void markDbTouched() { dbTouched = true; }
    public boolean dbTouched() { return dbTouched; }
}
