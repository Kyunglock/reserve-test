package com.example.enroll.domain;

public record Course(long id, int capacity, int enrolledCount, long version) {
    public boolean isFull() {
        return enrolledCount >= capacity;
    }
}
