package com.example.enroll.strategy;

import com.example.enroll.domain.EnrollMapper;
import com.example.enroll.domain.EnrollResult;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

/**
 * 방식 D: 정원 확인과 인원 증가를 조건부 UPDATE 한 번으로 처리하고 영향 행 수로 신청 가능 여부를 판단.
 * 이어지는 등록 INSERT 가 실패(예: 유니크 제약 위반)하면 예외가 전파되어 인원 증가까지 롤백된다.
 */
@Component
public class AtomicUpdateStrategy implements EnrollStrategy {
    private final EnrollMapper mapper;

    public AtomicUpdateStrategy(EnrollMapper mapper) { this.mapper = mapper; }

    @Override public StrategyType type() { return StrategyType.ATOMIC; }

    @Override
    @Transactional
    public EnrollResult enroll(long studentId, long courseId, boolean dbDuplicateCheck) {
        if (dbDuplicateCheck && mapper.countEnrollment(studentId, courseId) > 0) {
            return EnrollResult.DUPLICATE;
        }
        if (mapper.increaseCountIfAvailable(courseId) == 0) {
            return EnrollResult.FULL;
        }
        mapper.insertEnrollment(studentId, courseId);
        return EnrollResult.SUCCESS;
    }
}
