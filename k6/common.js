import http from 'k6/http';
import { Counter, Trend } from 'k6/metrics';

export const BASE_URL = __ENV.BASE_URL || 'http://lb:8080';

// 애플리케이션 응답 코드별 건수
export const RESULT_CODES = ['SUCCESS', 'FULL', 'FULL_CACHED', 'DUPLICATE', 'DUPLICATE_BLOCKED',
    'RETRY_EXHAUSTED', 'DEADLOCK', 'LOCK_TIMEOUT', 'ERROR', 'UNAUTHORIZED', 'OTHER'];
const counters = {};
RESULT_CODES.forEach((c) => { counters[c] = new Counter(`res_${c}`); });

// 수강신청 요청만의 응답시간 (로그인 제외)
export const enrollDuration = new Trend('enroll_duration', true);
export const enrollSuccessDuration = new Trend('enroll_success_duration', true);
export const loginFail = new Counter('login_fail');

// 200(성공)과 409(비즈니스 거절)는 정상 응답으로 취급
http.setResponseCallback(http.expectedStatuses(200, 409));

export function login(studentId) {
    const r = http.post(`${BASE_URL}/api/login?studentId=${studentId}`, null, { tags: { phase: 'login' } });
    if (r.status !== 200) {
        loginFail.add(1);
        return false;
    }
    return true;
}

export function enrollUrl(courseId) {
    return `${BASE_URL}/api/enrollments?courseId=${courseId}`;
}

export function record(r) {
    let code = 'OTHER';
    try {
        const v = r.json('result');
        if (RESULT_CODES.indexOf(v) >= 0) code = v;
    } catch (e) { /* JSON 이 아닌 응답(LB 오류 등) */ }
    counters[code].add(1);
    enrollDuration.add(r.timings.duration);
    if (code === 'SUCCESS') enrollSuccessDuration.add(r.timings.duration);
    return code;
}

export const TREND_STATS = ['avg', 'min', 'med', 'p(95)', 'p(99)', 'max'];

export function summaryTo(path) {
    return (data) => {
        const out = {};
        out[path] = JSON.stringify(data);
        return out;
    };
}
