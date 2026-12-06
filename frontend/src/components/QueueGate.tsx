// 대기열 관문: 좌석 화면 앞에서 줄을 서고, 입장(admitted)하면 좌석 화면을 보여 준다 (5단계 대기열의 화면 쪽).
// - 들어오면 줄 서기(POST enter, 멱등) → admitted면 바로 통과, waiting이면 poll_seconds마다 상태 확인
// - 상태 확인이 404(줄에 없음: 세션 만료 등)면 다시 줄 서기, 503·응답 없음은 5초 뒤 다시 시도
// - 좌석 화면에서 403 not_admitted(입장 세션 만료, 예매 확정 뒤 퇴장)를 받으면 reenter()로 다시 줄 선다
// 대기열이 꺼진 구성에서는 서버가 바로 admitted로 답하므로 지금까지와 같다.
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router";
import { api, ApiError, type QueueState } from "../api";
import { describe } from "./ErrorNotice";

const RETRY_MS = 5000;
const QUICK_RETRY_MS = 1000; // 처음 몇 번의 실패는 1초 뒤 조용히 다시 시도
const SHOW_ERROR_AFTER = 3; // 연속 3번 실패해야 화면에 알린다

const ReenterContext = createContext<() => void>(() => {});

/** 좌석 화면에서 403 not_admitted를 받았을 때 부른다 → 다시 줄 서기 */
export function useQueueReenter() {
  return useContext(ReenterContext);
}

export function isNotAdmitted(e: unknown): boolean {
  return e instanceof ApiError && e.status === 403 && e.reason === "not_admitted";
}

export default function QueueGate({ children }: { children: ReactNode }) {
  const concertId = Number(useParams().concertId);
  const qc = useQueryClient();
  const [q, setQ] = useState<QueueState | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [round, setRound] = useState(0);

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let failures = 0; // 연속 실패 수. 일시적인 끊김(가상 라우터 구간 등)은 조용히 다시 시도하고, 계속될 때만 알린다
    const step = async (enter: boolean) => {
      try {
        let st: QueueState;
        if (enter) {
          st = await api.queueEnter(concertId);
        } else {
          try {
            st = await api.queueStatus(concertId);
          } catch (e) {
            if (!(e instanceof ApiError && e.status === 404)) throw e;
            st = await api.queueEnter(concertId); // 줄에 없음 → 다시 줄 서기
          }
        }
        if (stopped) return;
        failures = 0;
        setError(null);
        setQ(st);
        if (st.state === "waiting") {
          timer = setTimeout(() => void step(false), Math.max(1, st.poll_seconds) * 1000);
        }
      } catch (e) {
        if (stopped) return;
        failures += 1;
        if (failures >= SHOW_ERROR_AFTER) setError(e);
        timer = setTimeout(() => void step(enter), failures < SHOW_ERROR_AFTER ? QUICK_RETRY_MS : RETRY_MS);
      }
    };
    setQ(null);
    setError(null);
    // 지난 좌석 조회 결과(403 포함)를 버린다: 남아 있으면 입장 직후 그 오류를 보고 또 줄을 서게 된다
    qc.removeQueries({ queryKey: ["seats", concertId] });
    void step(true);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [concertId, round, qc]);

  const reenter = useCallback(() => setRound((r) => r + 1), []);

  if (q?.state === "admitted") {
    return <ReenterContext.Provider value={reenter}>{children}</ReenterContext.Provider>;
  }
  if (q?.state === "soldout") {
    return (
      <section className="queue">
        <h1>매진</h1>
        <p>모든 좌석이 예매되었습니다.</p>
        <p>
          <Link to="/">공연 목록으로</Link>
        </p>
      </section>
    );
  }
  if (q?.state === "waiting") {
    return (
      <section className="queue">
        <h1>대기 중</h1>
        <p className="queue-pos">
          대기 순번 <strong>{q.position ?? "-"}</strong>번
        </p>
        <p className="hint">순서가 되면 자동으로 좌석 화면으로 넘어갑니다. 새로고침하지 않아도 됩니다.</p>
        {error !== null && <p className="notice warn">상태 확인 실패: {describe(error)} · 잠시 뒤 다시 확인합니다</p>}
      </section>
    );
  }
  return (
    <section className="queue">
      <p className="notice">대기열 확인 중…</p>
      {error !== null && <p className="notice warn">대기열에 들어가지 못했습니다: {describe(error)} · 잠시 뒤 다시 시도합니다</p>}
    </section>
  );
}
