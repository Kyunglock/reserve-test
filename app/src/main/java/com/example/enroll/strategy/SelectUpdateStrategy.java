package com.example.enroll.strategy;

import com.example.enroll.domain.Course;
import com.example.enroll.domain.EnrollMapper;
import com.example.enroll.domain.EnrollResult;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/** 방식 A: 조회 → 정원 확인 → 등록 → 인원 증가. 별도의 동시성 제어 없음. */
@Component
public class SelectUpdateStrategy implements EnrollStrategy {
    private final EnrollMapper mapper;

    public SelectUpdateStrategy(EnrollMapper mapper) { this.mapper = mapper; }

    @Override public StrategyType type() { return StrategyType.SELECT_UPDATE; }

    @Override
    @Transactional
    public EnrollResult enroll(long studentId, long courseId, boolean dbDuplicateCheck) {
        if (dbDuplicateCheck && mapper.countEnrollment(studentId, courseId) > 0) {
            return EnrollResult.DUPLICATE;
        }
        Course course = mapper.findCourse(courseId);
        if (course.isFull()) {
            return EnrollResult.FULL;
        }
        mapper.insertEnrollment(studentId, courseId);
        mapper.increaseCount(courseId);
        return EnrollResult.SUCCESS;
    }
}
