package com.example.enroll.api;

import com.example.enroll.domain.EnrollResult;
import com.example.enroll.metrics.BenchMetrics;
import com.example.enroll.metrics.RequestContext;
import jakarta.servlet.http.HttpSession;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.Map;

@RestController
public class EnrollmentController {
    static final String SESSION_STUDENT_ID = "studentId";

    private final EnrollmentService service;
    private final BenchMetrics metrics;

    public EnrollmentController(EnrollmentService service, BenchMetrics metrics) {
        this.service = service;
        this.metrics = metrics;
    }

    /**
     * 테스트 전용 로그인. 자격 증명 검증과 DB 조회 없이 세션에 학생 식별자만 저장한다.
     * 로그인은 측정 대상이 아니며, DB 지표가 수강신청 요청만 반영하도록 DB 를 건드리지 않는다.
     */
    @PostMapping("/api/login")
    public Map<String, Object> login(@RequestParam long studentId, HttpSession session) {
        session.setAttribute(SESSION_STUDENT_ID, studentId);
        return Map.of("studentId", studentId);
    }

    @PostMapping("/api/enrollments")
    public ResponseEntity<Map<String, Object>> enroll(@RequestParam long courseId, HttpSession session) {
        Object studentId = session.getAttribute(SESSION_STUDENT_ID);
        if (studentId == null) {
            return ResponseEntity.status(401).body(Map.of("result", "UNAUTHORIZED"));
        }
        RequestContext ctx = RequestContext.begin();
        EnrollResult result;
        try {
            result = service.enroll((Long) studentId, courseId);
        } finally {
            RequestContext.end();
        }
        metrics.result(result);
        if (ctx.dbTouched()) {
            metrics.dbAccessRequest();
        }
        return ResponseEntity.status(result.httpStatus()).body(Map.of("result", result.name()));
    }
}
