// D: web 1대 처리 성능 — 고정 도착률(constant-arrival-rate)로 /seats 한 단계 부하.
// 단계마다 따로 실행해 단계별 지표를 분리한다 (실행: tests/load/run_d.sh).
//
// 환경변수: TARGET (예: http://192.168.0.x), REQ_PATH (기본 /seats), RATE (초당 요청), DURATION (예: 60s), OUT (요약 JSON 경로)
// 도착률 방식이라 서버가 느려져도 요청 발사 속도가 유지된다. VU가 모자라 못 보낸 요청은 dropped_iterations로 남는다.
import http from "k6/http";

const target = __ENV.TARGET;
const reqPath = __ENV.REQ_PATH || "/seats";
const rate = Number(__ENV.RATE || 50);
const duration = __ENV.DURATION || "60s";

export const options = {
  scenarios: {
    step: {
      executor: "constant-arrival-rate",
      rate: rate,
      timeUnit: "1s",
      duration: duration,
      preAllocatedVUs: Math.max(20, rate),
      maxVUs: Math.max(50, rate * 3),
    },
  },
  // 판정이 아니라 기록용 (SLO 후보: p95 < 500ms, 실패율 < 1%)
  thresholds: {
    http_req_duration: ["p(95)<500"],
    http_req_failed: ["rate<0.01"],
  },
  summaryTrendStats: ["min", "med", "p(90)", "p(95)", "p(99)", "max", "avg"],
};

export default function () {
  http.get(`${target}${reqPath}`, { timeout: "5s" });
}

export function handleSummary(data) {
  const out = {};
  if (__ENV.OUT) out[__ENV.OUT] = JSON.stringify(data, null, 1);
  return out;
}
