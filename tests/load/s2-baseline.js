// L1 기준선 (4단계 지시서 2절): 50 → 100 VU, 단계마다 STEP_HOLD 유지. 정상 상태 p95, 노드당 처리량
// L0 워밍업도 이 파일로: STEPS=20 STEP_HOLD=1m TEST_ID=L0 (결과 표에 넣지 않음)
// 흐름·환경변수: lib/s2-flow.js, 실행 예: S2-README.md
import { buildOptions, envDuration, setupRun, stepStages, summarize, userSession } from "./lib/s2-flow.js";

const plan = stepStages(
  __ENV.STEPS || "50,100",
  envDuration("RAMP", "10s"),
  envDuration("STEP_HOLD", "2m"),
  envDuration("RAMP_DOWN", "10s"),
);

export const options = buildOptions(plan.stages);
export const setup = () => setupRun(plan.stages, plan.labels);
export default userSession;
export const handleSummary = summarize;
