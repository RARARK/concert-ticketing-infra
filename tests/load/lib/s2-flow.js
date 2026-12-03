// S2 사용자 흐름 공통 모듈 (4단계 지시서 5-1, 기획서 4절 규모 가정).
// s2-baseline.js(L0·L1)·s2-step.js(L2)·s2-spike.js(L3)가 같이 쓴다. 사용법은 tests/load/S2-README.md
//
// 반복(iteration) 1번 = 새 사용자 1명의 방문 (새 UUID, 새 브라우저처럼 ETag 없음).
// VU 수 = 동시에 사이트에 있는 사용자 수. 예매를 마친 사용자가 나가면 같은 VU가 다음 사용자가 된다.
//
//   공연 목록 → 좌석 배치도 → 좌석 상태 폴링(POLL_MS, If-None-Match) PICK_POLLS번 보고
//   → 빈 좌석 선택(FRONT_RATIO 확률로 앞 구역) → 선점 → (409면 상태 다시 받고 다른 좌석, HOLD_RETRIES번까지)
//   → PAY_THINK_MS(±THINK_JITTER) 뒤 결제(응답 못 받으면 같은 hold_id로 PAY_RETRIES번 재시도, 프론트와 같음) → 예매 내역
//   빈 좌석이 없으면(매진): 풀릴 때까지 SOLDOUT_WAIT_S초 동안 폴링하며 기다리다 나감
//
// 에러율(SLO): 5xx·응답 없음(타임아웃·연결 오류)만 실패로 센다. 409(이미 선점·예매)·402·404는 정상 업무 응답 → 결과별 카운터
// 로그: 응답 본문·사용자 ID를 출력하지 않는다.
import http from "k6/http";
import { sleep } from "k6";
import { Counter, Trend } from "k6/metrics";

// ---------- 설정 (환경변수) ----------

function env(name, def) {
  const v = __ENV[name];
  return v === undefined || v === "" ? def : v;
}

function num(name, def, min, max) {
  const raw = env(name, String(def));
  const v = Number(raw);
  if (!Number.isFinite(v) || v < min || v > max) {
    throw new Error(`${name}=${raw}: ${min}~${max} 범위의 숫자여야 한다`);
  }
  return v;
}

// "10s", "2m", "1m30s", "1h" → 밀리초
export function durationMs(s) {
  const m = /^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$/.exec(s);
  if (!s || !m) throw new Error(`시간 형식 오류: "${s}" (예: 10s, 2m, 1m30s)`);
  return ((Number(m[1] || 0) * 60 + Number(m[2] || 0)) * 60 + Number(m[3] || 0)) * 1000;
}

export function envDuration(name, def) {
  const v = env(name, def);
  durationMs(v); // 형식 검사
  return v;
}

const baseUrl = env("BASE_URL", "").replace(/\/+$/, "");
if (!/^https?:\/\/[A-Za-z0-9.\-:[\]]+$/.test(baseUrl)) {
  throw new Error("BASE_URL이 필요하다 (예: http://<LB 주소>, 경로 없이)");
}

export const cfg = {
  baseUrl,
  testId: env("TEST_ID", "s2"),
  concertId: num("CONCERT_ID", 1, 1, 1e9),
  pollMs: num("POLL_MS", 1500, 100, 60000), // 기획서: 좌석 폴링 1~2초, 프론트 1.5초
  frontRatio: num("FRONT_RATIO", 0.7, 0, 1), // 기획서: 70%가 앞 구역(250석)
  frontZone: env("FRONT_ZONE", "A"), // 무대 쪽 첫 구역 (좌석 id 1~250)
  pickPolls: num("PICK_POLLS", 2, 1, 100), // 배치도를 몇 번 갱신해 보고 고르는지 (2 = 약 1.5초 본 뒤 클릭)
  holdRetries: num("HOLD_RETRIES", 3, 0, 20), // 409 뒤 다른 좌석 재시도 횟수
  repickMs: num("REPICK_MS", 500, 0, 60000), // 409 뒤 다시 고르기까지 (사람 반응)
  payThinkMs: num("PAY_THINK_MS", 2000, 0, 600000), // 결제 화면에서 결제 버튼까지
  thinkJitter: num("THINK_JITTER", 0.5, 0, 1), // 사람 대기(PAY_THINK·REPICK)를 ±비율로 흔듦. 고정값이면 모든 VU가 같은 간격으로 움직여 서버 keepalive(2초) 같은 경계에 한꺼번에 걸린다
  abandonRatio: num("ABANDON_RATIO", 0, 0, 1), // 선점 후 결제하지 않고 떠나는 비율 (기본 0 = 지시서 5-1 흐름 그대로). 좌석은 HOLD_TTL 뒤 풀림
  payRetries: num("PAY_RETRIES", 2, 0, 5), // 프론트 Checkout.tsx RETRIES와 같음
  payRetryMs: num("PAY_RETRY_MS", 500, 0, 60000),
  soldoutWaitS: num("SOLDOUT_WAIT_S", 30, 0, 3600),
  timeout: envDuration("REQ_TIMEOUT", "5s"), // 프론트 fetch 제한과 같음
  expectLockMode: env("EXPECT_LOCK_MODE", ""), // 설정하면 실행 전 /api/version 플래그가 다를 때 중단
  expectCache: env("EXPECT_CACHE_ENABLED", ""),
};

// ---------- 지표 ----------

// API별 응답 시간 (요약 JSON에 API별 p95가 남도록 Trend를 따로 둔다. 원시 요청에는 name 태그도 붙음)
export const APIS = ["concerts", "layout", "seats", "holds", "payments", "bookings"];
const T = {};
for (const a of APIS) T[a] = new Trend(`s2_api_${a}`, true);

// 결과별 카운터 (응답 코드·사유별). 매진 후 409가 늘어나는 것을 오류와 구분해 본다
export const COUNTERS = [
  "seats_200", "seats_304", "seats_error",
  "hold_ok", "hold_conflict_held", "hold_conflict_sold", "hold_not_found", "hold_error", "hold_other",
  "pay_ok", "pay_idempotent", "pay_failed_402", "pay_seat_taken", "pay_hold_expired", "pay_not_found",
  "pay_deadline_503", "pay_error", "pay_other",
  "session_booked", "session_gave_up", "session_soldout", "session_abandoned", "session_error",
  "soldout_polls",
];
const C = {};
for (const n of COUNTERS) C[n] = new Counter(`s2_${n}`);

// VU가 처음으로 "빈 좌석 0"을 본 시각 (시작 후 초). 최솟값 = 매진이 처음 관찰된 시점
const soldoutSeen = new Trend("s2_soldout_seen_s");

// 5xx·응답 없음(status 0)만 http_req_failed에 들어가게 한다 (304·409 등은 정상)
http.setResponseCallback(http.expectedStatuses({ min: 200, max: 499 }));

// ---------- VU 상태 (반복 사이에 유지) ----------

let phase = "open"; // 마지막으로 본 상태: open(빈 좌석 있음) / soldout(없음). 모든 요청에 태그로 붙음
let zones = null; // layout에서 만든 좌석 인덱스 (layout은 바뀌지 않음)
let soldoutRecorded = false;

// ---------- 도구 ----------

function uuid() {
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

// 사람의 대기 시간: ms × (1 ± THINK_JITTER) 균등 분포
function think(ms) {
  const j = cfg.thinkJitter;
  sleep((ms * (1 - j + 2 * j * Math.random())) / 1000);
}

function parse(res) {
  try {
    return res.json();
  } catch (e) {
    return null;
  }
}

function call(method, name, path, body, headers) {
  const params = {
    headers: Object.assign({ Accept: "application/json" }, headers),
    tags: { name, phase },
    timeout: cfg.timeout,
  };
  let payload = null;
  if (body !== null) {
    params.headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const res = http.request(method, cfg.baseUrl + path, payload, params);
  T[name].add(res.timings.duration, { phase });
  return res;
}

const failed = (res) => res.status === 0 || res.status >= 500;

function buildZones(layout) {
  if (!layout || !Array.isArray(layout.seats) || layout.seats.length === 0) return null;
  const ids = [];
  const front = [];
  const other = [];
  layout.seats.forEach((s, i) => {
    ids.push(s[0]);
    (s[1] === cfg.frontZone ? front : other).push(i);
  });
  if (front.length === 0) throw new Error(`FRONT_ZONE=${cfg.frontZone} 구역이 layout에 없다`);
  return { ids, front, other };
}

function randomFree(indices, status) {
  const free = [];
  for (const i of indices) if (status.charCodeAt(i) === 65 /* A */) free.push(i);
  return free.length ? free[Math.floor(Math.random() * free.length)] : -1;
}

// 빈 좌석 하나 고르기: FRONT_RATIO 확률로 앞 구역, 원하는 쪽이 다 찼으면 다른 쪽. 없으면 null(매진)
function pickSeat(status) {
  const wantFront = Math.random() < cfg.frontRatio;
  let i = randomFree(wantFront ? zones.front : zones.other, status);
  if (i < 0) i = randomFree(wantFront ? zones.other : zones.front, status);
  return i < 0 ? null : zones.ids[i];
}

// ---------- setup: 대상 확인, 플래그 기록, 단계 경계 시각 출력 ----------

const KST_MS = 9 * 3600 * 1000;
const kst = (ms) => new Date(ms + KST_MS).toISOString().slice(11, 19);
const utc = (ms) => new Date(ms).toISOString().replace(/\.\d+Z$/, "Z");

// stages: [{duration, target}], labels: 같은 길이의 설명
export function setupRun(stages, labels) {
  // 두 web 모두의 플래그를 보려고 여러 번 묻는다 (LB 라운드로빈)
  const nodes = {};
  for (let i = 0; i < 8; i++) {
    const r = http.get(`${cfg.baseUrl}/api/version`, { timeout: "5s", tags: { name: "version" } });
    const b = r.status === 200 ? parse(r) : null;
    if (!b) throw new Error(`/api/version 응답 오류 (status ${r.status}): 대상 주소와 앱 상태를 확인`);
    nodes[b.node] = { version: b.version, flags: b.flags };
  }
  for (const [node, v] of Object.entries(nodes)) {
    console.log(`FLAGS node=${node} version=${v.version} ${JSON.stringify(v.flags)}`);
    if (cfg.expectLockMode && v.flags.lock_mode !== cfg.expectLockMode) {
      throw new Error(`node ${node}: lock_mode=${v.flags.lock_mode}, 기대 ${cfg.expectLockMode} → 측정 중단`);
    }
    if (cfg.expectCache && String(v.flags.cache_enabled) !== cfg.expectCache) {
      throw new Error(`node ${node}: cache_enabled=${v.flags.cache_enabled}, 기대 ${cfg.expectCache} → 측정 중단`);
    }
  }

  const t0 = Date.now();
  const bounds = [];
  let t = t0;
  stages.forEach((s, i) => {
    const end = t + durationMs(s.duration);
    bounds.push({ stage: i, label: labels[i], target: s.target, start_utc: utc(t), end_utc: utc(end), start_kst: kst(t), end_kst: kst(end) });
    t = end;
  });
  console.log(`TEST ${cfg.testId} base=${cfg.baseUrl} poll=${cfg.pollMs}ms front=${cfg.frontRatio} (zone ${cfg.frontZone})`);
  for (const b of bounds) {
    console.log(`STAGE ${cfg.testId} #${b.stage} ${b.label} KST ${b.start_kst}~${b.end_kst} (UTC ${b.start_utc}~${b.end_utc})`);
  }
  console.log(`STAGE ${cfg.testId} 끝난 뒤 최대 30초 정리(gracefulRampDown) 가능`);
  return { test_id: cfg.testId, t0, t0_utc: utc(t0), stages: bounds, nodes, cfg };
}

// ---------- 사용자 1명 ----------

export function userSession(data) {
  const pollS = cfg.pollMs / 1000;
  const user = { "X-User-Id": uuid() };
  const cid = cfg.concertId;
  let etag = null;
  let status = null;

  const giveUpWithError = () => {
    C.session_error.add(1);
    sleep(pollS); // 오류 직후 바로 새 사용자로 몰아치지 않게 (프론트도 폴링 주기로 다시 시도)
  };

  function poll() {
    const r = call("GET", "seats", `/api/concerts/${cid}/seats`, null, etag ? { "If-None-Match": `"${etag}"` } : {});
    if (r.status === 304 && status !== null) {
      C.seats_304.add(1);
    } else if (r.status === 200) {
      const b = parse(r);
      if (b && typeof b.seats === "string") {
        etag = b.version;
        status = b.seats;
        C.seats_200.add(1);
      } else {
        C.seats_error.add(1);
      }
    } else {
      C.seats_error.add(1); // 화면은 이전 상태를 그대로 보여 줌
    }
    if (status !== null) {
      phase = status.indexOf("A") >= 0 ? "open" : "soldout";
      if (phase === "soldout" && !soldoutRecorded) {
        soldoutRecorded = true;
        soldoutSeen.add((Date.now() - data.t0) / 1000);
      }
    }
  }

  // 1) 메인: 공연 목록
  if (failed(call("GET", "concerts", "/api/concerts", null, user))) return giveUpWithError();

  // 2) 좌석 배치도: layout + 상태 폴링
  const lr = call("GET", "layout", `/api/concerts/${cid}/layout`, null, user);
  if (lr.status !== 200) return giveUpWithError();
  if (zones === null) zones = buildZones(parse(lr));
  if (zones === null) return giveUpWithError();

  for (let i = 0; i < cfg.pickPolls; i++) {
    if (i > 0) sleep(pollS);
    poll();
  }

  // 3) 좌석 선택 → 선점
  let hold = null;
  for (let attempt = 0; hold === null; attempt++) {
    if (status === null) return giveUpWithError(); // 상태를 한 번도 못 받음

    let seat = pickSeat(status);
    if (seat === null) {
      // 빈 좌석 없음: 선점이 풀리기를 기다리며 폴링
      const until = Date.now() + cfg.soldoutWaitS * 1000;
      while (seat === null && Date.now() < until) {
        sleep(pollS);
        poll();
        C.soldout_polls.add(1);
        if (status !== null) seat = pickSeat(status);
      }
      if (seat === null) {
        C.session_soldout.add(1);
        return;
      }
    }

    const r = call("POST", "holds", "/api/holds", { concert_id: cid, seat_id: seat }, user);
    if (r.status === 201) {
      hold = parse(r);
      if (!hold || !hold.hold_id) {
        C.hold_other.add(1);
        return giveUpWithError();
      }
      C.hold_ok.add(1);
      break;
    }
    if (r.status === 409) {
      const reason = (parse(r) || {}).reason;
      (reason === "sold" ? C.hold_conflict_sold : C.hold_conflict_held).add(1);
      if (attempt >= cfg.holdRetries) {
        C.session_gave_up.add(1);
        return;
      }
      think(cfg.repickMs);
      poll(); // 프론트도 409 뒤 상태를 다시 받는다
      continue;
    }
    if (failed(r)) {
      C.hold_error.add(1);
      return giveUpWithError();
    }
    (r.status === 404 ? C.hold_not_found : C.hold_other).add(1);
    return giveUpWithError();
  }

  // 4) 결제 → 확정 (ABANDON_RATIO만큼은 결제하지 않고 떠남: 선점은 TTL로 풀림)
  think(cfg.payThinkMs);
  if (Math.random() < cfg.abandonRatio) {
    C.session_abandoned.add(1);
    return;
  }
  let booked = false;
  for (let attempt = 0; ; attempt++) {
    const r = call("POST", "payments", "/api/payments", { hold_id: hold.hold_id }, user);
    if (r.status === 201) {
      C.pay_ok.add(1);
      booked = true;
      break;
    }
    if (r.status === 200) {
      C.pay_idempotent.add(1); // 앞선 시도가 실제로는 확정됨 (D12)
      booked = true;
      break;
    }
    if (failed(r)) {
      const deadline = r.status === 503 && (parse(r) || {}).dependency === "deadline";
      (deadline ? C.pay_deadline_503 : C.pay_error).add(1);
      if (attempt < cfg.payRetries) {
        sleep(cfg.payRetryMs / 1000);
        continue;
      }
      return giveUpWithError();
    }
    if (r.status === 409) {
      const reason = (parse(r) || {}).reason;
      (reason === "seat_taken" ? C.pay_seat_taken : C.pay_hold_expired).add(1);
    } else if (r.status === 402) {
      C.pay_failed_402.add(1);
    } else if (r.status === 404) {
      C.pay_not_found.add(1);
    } else {
      C.pay_other.add(1);
    }
    break; // 409·402·404: 이 사용자는 예매 실패로 나감 (재선택은 하지 않음)
  }
  if (!booked) return;

  // 5) 예매 내역
  C.session_booked.add(1);
  call("GET", "bookings", "/api/bookings", null, user);
}

// ---------- 결과 요약 ----------

function fmt(v) {
  return v === undefined || v === null ? "-" : v.toFixed(1);
}

export function summarize(data) {
  const m = data.metrics;
  const setup = data.setup_data || {};
  const lines = [];
  const ended = Date.now();
  lines.push(`\n=== ${setup.test_id || cfg.testId} 결과 (시작 ${setup.t0_utc || "?"}, 끝 ${utc(ended)}, KST ${setup.t0 ? kst(setup.t0) : "?"}~${kst(ended)}) ===`);
  lines.push("API         count     p50     p95     p99     max   (ms)");
  for (const a of APIS) {
    const t = m[`s2_api_${a}`];
    if (!t) continue;
    const v = t.values;
    lines.push(`${a.padEnd(10)} ${String(v.count).padStart(6)} ${fmt(v.med).padStart(7)} ${fmt(v["p(95)"]).padStart(7)} ${fmt(v["p(99)"]).padStart(7)} ${fmt(v.max).padStart(7)}`);
  }
  const reqs = m.http_reqs ? m.http_reqs.values : {};
  const fail = m.http_req_failed ? m.http_req_failed.values : {};
  lines.push(`요청 ${reqs.count || 0}건, ${fmt(reqs.rate)} RPS, 에러율(5xx·응답 없음) ${((fail.rate || 0) * 100).toFixed(3)}% (${fail.passes || 0}건)`);
  if (m.vus_max) lines.push(`VU 최대 ${m.vus_max.values.max}`);
  const counts = COUNTERS.map((n) => [n, m[`s2_${n}`] ? m[`s2_${n}`].values.count : 0]).filter(([, c]) => c > 0);
  lines.push("결과별: " + counts.map(([n, c]) => `${n}=${c}`).join(" "));
  if (m.s2_soldout_seen_s) lines.push(`매진 처음 관찰: 시작 후 ${fmt(m.s2_soldout_seen_s.values.min)}초 (이후 요청은 phase=soldout 태그)`);
  lines.push("SLO 판정 (기록만, k6를 멈추지 않음):");
  for (const [name, metric] of Object.entries(m)) {
    if (!metric.thresholds) continue;
    for (const [expr, r] of Object.entries(metric.thresholds)) {
      lines.push(`  ${r.ok ? "충족" : "미달"}  ${name} ${expr}`);
    }
  }
  const out = { stdout: lines.join("\n") + "\n" };
  if (__ENV.SUMMARY_OUT) out[__ENV.SUMMARY_OUT] = JSON.stringify(data, null, 1);
  return out;
}

// 모든 시나리오 공통 options (stages만 다름)
export function buildOptions(stages) {
  return {
    scenarios: {
      s2: {
        executor: "ramping-vus",
        startVUs: 0,
        stages,
        gracefulRampDown: "30s",
        gracefulStop: "30s",
      },
    },
    // SLO (기획서 1절). abortOnFail 없음 → 미달이어도 끝까지 돈다 (중단은 지시서 4절 기준으로 사람이)
    thresholds: {
      s2_api_seats: ["p(95)<300"],
      s2_api_holds: ["p(95)<500", "p(99)<1000"],
      http_req_failed: ["rate<0.001"],
    },
    summaryTrendStats: ["avg", "min", "med", "p(90)", "p(95)", "p(99)", "max", "count"],
    setupTimeout: "60s",
  };
}

// "100,300,500,1000" → 단계마다 RAMP 동안 올리고 HOLD 동안 유지, 끝에 RAMP_DOWN으로 0
export function stepStages(stepsCsv, ramp, hold, rampDown) {
  const steps = stepsCsv.split(",").map((s) => Number(s.trim()));
  if (steps.length === 0 || steps.some((v) => !Number.isInteger(v) || v < 1 || v > 5000)) {
    throw new Error(`STEPS=${stepsCsv}: 1~5000 정수를 쉼표로`);
  }
  const stages = [];
  const labels = [];
  for (const v of steps) {
    stages.push({ duration: ramp, target: v });
    labels.push(`ramp→${v}`);
    stages.push({ duration: hold, target: v });
    labels.push(`hold ${v}`);
  }
  stages.push({ duration: rampDown, target: 0 });
  labels.push("ramp→0");
  return { stages, labels };
}
