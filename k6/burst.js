// 버스트 테스트: 시나리오 A(동일 사용자 중복 요청), 시나리오 B(마감 강좌 집중 요청), 정원 초과 방지 테스트 공용.
//
// 모든 가상 사용자(VU)는 서로 다른 학생으로 로그인한 뒤 같은 시각(startAt)까지 대기했다가 동시에 요청을 시작한다.
//   USERS       동시 사용자 수 (= VU 수)
//   REQS        사용자당 요청 횟수
//   MODE        seq: 사용자별 순차 요청 / concurrent: 사용자별 동시 요청
//   PARALLELISM concurrent 모드에서 사용자 1명이 동시에 여는 요청 수 상한
//   COURSE_ID   대상 강좌
//   ID_OFFSET   학생 ID 시작 오프셋
//   LEAD_MS     로그인 완료를 기다리는 시간 (모든 VU 가 이 안에 로그인해야 한다)
import http from 'k6/http';
import { sleep } from 'k6';
import exec from 'k6/execution';
import { Counter, Trend } from 'k6/metrics';
import { login, enrollUrl, record, TREND_STATS, summaryTo } from './common.js';

const USERS = parseInt(__ENV.USERS || '100');
const REQS = parseInt(__ENV.REQS || '1');
const MODE = __ENV.MODE || 'seq';
const PARALLELISM = parseInt(__ENV.PARALLELISM || '8');
const COURSE_ID = __ENV.COURSE_ID || '1';
const ID_OFFSET = parseInt(__ENV.ID_OFFSET || '0');
const LEAD_MS = parseInt(__ENV.LEAD_MS || '3000');

const lateStarts = new Counter('late_starts');       // startAt 이후에야 준비된 VU 수 (0 이어야 유효)
const finishOffset = new Trend('finish_offset_ms');  // startAt 기준 각 VU 의 종료 시각. max = 버스트 소요 시간

export const options = {
    scenarios: {
        burst: { executor: 'per-vu-iterations', vus: USERS, iterations: 1, maxDuration: '10m' },
    },
    batch: PARALLELISM,
    batchPerHost: PARALLELISM,
    summaryTrendStats: TREND_STATS,
};

export function setup() {
    return { startAt: Date.now() + LEAD_MS };
}

export default function (data) {
    const studentId = ID_OFFSET + exec.vu.idInTest;
    if (!login(studentId)) return;

    const wait = data.startAt - Date.now();
    if (wait > 0) sleep(wait / 1000); else lateStarts.add(1);

    const url = enrollUrl(COURSE_ID);
    if (MODE === 'concurrent' && REQS > 1) {
        const reqs = [];
        for (let i = 0; i < REQS; i++) reqs.push(['POST', url, null]);
        http.batch(reqs).forEach(record);
    } else {
        for (let i = 0; i < REQS; i++) record(http.post(url, null));
    }
    finishOffset.add(Date.now() - data.startAt);
}

export const handleSummary = summaryTo(__ENV.OUT || '/results/tmp/burst.json');
