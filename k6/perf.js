// 지속 부하 성능 테스트 (closed model: 고정 VU 가 응답을 받는 즉시 다음 요청을 보낸다).
//
// 정원 마감 뒤의 빠른 거절 응답이 TPS 를 부풀리지 않도록 정원이 사실상 무한인 강좌 COURSES 개에 분산하며,
// 각 VU 는 한 학생으로 COURSES 개 강좌를 한 번씩 신청한 뒤 새 학생으로 다시 로그인한다.
// 따라서 모든 수강신청 요청은 (학생, 강좌) 조합이 유일하고 정상 처리되면 SUCCESS 여야 한다.
// 로그인은 DB 를 사용하지 않으며 응답시간 지표(enroll_duration)에서 제외된다.
import http from 'k6/http';
import exec from 'k6/execution';
import { login, enrollUrl, record, TREND_STATS, summaryTo } from './common.js';

const VUS = parseInt(__ENV.VUS || '100');
const DURATION = __ENV.DURATION || '30s';
const COURSES = parseInt(__ENV.COURSES || '20');
const COURSE_BASE = parseInt(__ENV.COURSE_BASE || '101');
const ID_OFFSET = parseInt(__ENV.ID_OFFSET || '1000000');
// RATE 를 지정하면 고정 도착률(open model)로 초당 RATE 건의 수강신청을 서버 응답 속도와 무관하게 투입한다.
// 서버가 따라오지 못하면 VU 가 MAX_VUS 까지 늘어난 뒤 dropped_iterations(보내지 못한 요청)가 발생한다.
const RATE = parseInt(__ENV.RATE || '0');
const MAX_VUS = parseInt(__ENV.MAX_VUS || '2000');
// 지정하면 각 VU 가 한 번만 로그인한 뒤 이 강좌 하나에만 계속 요청한다(마감 강좌 지속 부하).
const FIXED_COURSE = __ENV.FIXED_COURSE || '';

export const options = {
    scenarios: {
        sustained: RATE > 0
            ? { executor: 'constant-arrival-rate', rate: RATE, timeUnit: '1s', duration: DURATION,
                preAllocatedVUs: Math.min(MAX_VUS, 500), maxVUs: MAX_VUS, gracefulStop: '30s' }
            : { executor: 'constant-vus', vus: VUS, duration: DURATION, gracefulStop: '30s' },
    },
    noCookiesReset: true,   // 반복(iteration) 사이에 세션 쿠키 유지
    summaryTrendStats: TREND_STATS,
};

let generation = 0;
let idx = COURSES;   // 첫 반복에서 로그인하도록

export default function () {
    const vu = exec.vu.idInTest;
    if (FIXED_COURSE) {
        if (generation === 0) {
            if (!login(ID_OFFSET + vu)) return;
            generation = 1;
        }
        record(http.post(enrollUrl(FIXED_COURSE), null));
        return;
    }
    if (idx >= COURSES) {
        generation++;
        idx = 0;
        if (!login(ID_OFFSET + vu * 10000 + generation)) {
            idx = COURSES;
            return;
        }
    }
    const courseId = COURSE_BASE + ((vu + idx) % COURSES);
    idx++;
    record(http.post(enrollUrl(courseId), null));
}

export const handleSummary = summaryTo(__ENV.OUT || '/results/tmp/perf.json');
