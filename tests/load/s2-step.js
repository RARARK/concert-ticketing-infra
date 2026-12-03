// L2 단계 부하 (4단계 지시서 2절, 8절 결정 2): 100 → 300 → 500 → 1,000 VU, 단계마다 2분 유지. SLO가 깨지는 지점
// 중단 기준(지시서 4절: 에러율 20% 이상 또는 p95 3초 초과가 1분 이상)은 사람이 Grafana로 보고 Ctrl+C (요약은 그때까지로 남음)
// 흐름·환경변수: lib/s2-flow.js, 실행 예: S2-README.md
import { buildOptions, envDuration, setupRun, stepStages, summarize, userSession } from "./lib/s2-flow.js";

const plan = stepStages(
  __ENV.STEPS || "100,300,500,1000",
  envDuration("RAMP", "10s"),
  envDuration("STEP_HOLD", "2m"),
  envDuration("RAMP_DOWN", "10s"),
);

export const options = buildOptions(plan.stages);
export const setup = () => setupRun(plan.stages, plan.labels);
export default userSession;
export const handleSummary = summarize;
