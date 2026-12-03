// L3 스파이크 (4단계 지시서 2절): 0 → 1,000 VU (10초) → 3분 유지 → 0. 오픈 정각 폭주 재현
// 흐름·환경변수: lib/s2-flow.js, 실행 예: S2-README.md
import { buildOptions, envDuration, setupRun, summarize, userSession } from "./lib/s2-flow.js";

const vus = Number(__ENV.SPIKE_VUS || 1000);
if (!Number.isInteger(vus) || vus < 1 || vus > 5000) throw new Error(`SPIKE_VUS=${__ENV.SPIKE_VUS}: 1~5000 정수`);

const stages = [
  { duration: envDuration("SPIKE_RAMP", "10s"), target: vus },
  { duration: envDuration("SPIKE_HOLD", "3m"), target: vus },
  { duration: envDuration("RAMP_DOWN", "10s"), target: 0 },
];
const labels = [`spike 0→${vus}`, `hold ${vus}`, "ramp→0"];

export const options = buildOptions(stages);
export const setup = () => setupRun(stages, labels);
export default userSession;
export const handleSummary = summarize;
