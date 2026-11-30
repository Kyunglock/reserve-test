package com.example.enroll.domain;

import org.apache.ibatis.annotations.Insert;
import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;
import org.apache.ibatis.annotations.Update;

/**
 * 각 SQL 앞의 주석 태그는 쿼리 유형별 실행 횟수 집계(SqlCountingListener)에 쓰인다.
 */
@Mapper
public interface EnrollMapper {

    @Select("/* dup_select */ SELECT COUNT(*) FROM enrollment WHERE student_id = #{studentId} AND course_id = #{courseId}")
    int countEnrollment(@Param("studentId") long studentId, @Param("courseId") long courseId);

    @Select("/* capacity_select */ SELECT id, capacity, enrolled_count, version FROM course WHERE id = #{courseId}")
    Course findCourse(@Param("courseId") long courseId);

    @Select("/* capacity_select_for_update */ SELECT id, capacity, enrolled_count, version FROM course WHERE id = #{courseId} FOR UPDATE")
    Course findCourseForUpdate(@Param("courseId") long courseId);

    @Update("/* count_update */ UPDATE course SET enrolled_count = enrolled_count + 1 WHERE id = #{courseId}")
    int increaseCount(@Param("courseId") long courseId);

    @Update("/* versioned_update */ UPDATE course SET enrolled_count = enrolled_count + 1, version = version + 1 "
            + "WHERE id = #{courseId} AND version = #{version}")
    int increaseCountIfVersion(@Param("courseId") long courseId, @Param("version") long version);

    @Update("/* atomic_update */ UPDATE course SET enrolled_count = enrolled_count + 1 "
            + "WHERE id = #{courseId} AND enrolled_count < capacity")
    int increaseCountIfAvailable(@Param("courseId") long courseId);

    @Insert("/* enrollment_insert */ INSERT INTO enrollment (student_id, course_id) VALUES (#{studentId}, #{courseId})")
    int insertEnrollment(@Param("studentId") long studentId, @Param("courseId") long courseId);
}
