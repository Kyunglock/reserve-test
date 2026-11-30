package com.example.enroll.strategy;

import com.example.enroll.domain.Course;
import com.example.enroll.domain.EnrollMapper;
import com.example.enroll.domain.EnrollResult;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/** 방식 B: SELECT ... FOR UPDATE 로 강좌 행을 잠근 채 정원 확인부터 인원 증가까지 수행. */
@Component
public class PessimisticLockStrategy implements EnrollStrategy {
    private final EnrollMapper mapper;

    public PessimisticLockStrategy(EnrollMapper mapper) { this.mapper = mapper; }

    @Override public StrategyType type() { return StrategyType.PESSIMISTIC; }

    @Override
    @Transactional
    public EnrollResult enroll(long studentId, long courseId, boolean dbDuplicateCheck) {
        if (dbDuplicateCheck && mapper.countEnrollment(studentId, courseId) > 0) {
            return EnrollResult.DUPLICATE;
        }
        Course course = mapper.findCourseForUpdate(courseId);
        if (course.isFull()) {
            return EnrollResult.FULL;
        }
        mapper.insertEnrollment(studentId, courseId);
        mapper.increaseCount(courseId);
        return EnrollResult.SUCCESS;
    }
}
