import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router";
import { api, ApiError } from "../api";
import { removeHold, useMyHolds, type MyHold } from "../holds";
import { formatPrice, seatLabel } from "../format";
import { describe } from "../components/ErrorNotice";

type Phase =
  | { kind: "idle" }
  | { kind: "paying"; attempt: number }
  | { kind: "done"; bookingId: number }
  | { kind: "failed" } // 402: 다시 시도 가능 (hold 유지)
  | { kind: "conflict"; text: string } // 409·404: 좌석 다시 고르기
  | { kind: "error"; text: string } // 재시도해도 응답 없음
  | { kind: "expired" };

const RETRIES = 2; // 응답을 받지 못하면(네트워크·5xx) 같은 hold_id로 다시 보낸다: 서버가 기존 예매를 돌려줌 (D12)
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export default function Checkout() {
  const { holdId = "" } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const holds = useMyHolds();
  // 결제 성공·만료로 저장소에서 지워져도 화면은 유지되도록 처음 값을 붙잡아 둔다
  const [hold] = useState<MyHold | undefined>(() => holds.find((h) => h.holdId === holdId));
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [now, setNow] = useState(() => Date.now());

  const concertQ = useQuery({ queryKey: ["concerts"], queryFn: api.concerts, enabled: !!hold });
  const layoutQ = useQuery({
    queryKey: ["layout", hold?.concertId],
    queryFn: () => api.layout(hold!.concertId),
    enabled: !!hold,
    staleTime: Infinity,
  });

  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(t);
  }, []);

  const remaining = hold ? Math.max(0, hold.deadline - now) : 0;
  const active = phase.kind === "idle" || phase.kind === "failed";
  useEffect(() => {
    if (hold && remaining === 0 && active) {
      removeHold(hold.holdId);
      setPhase({ kind: "expired" });
    }
  }, [hold, remaining, active]);

  if (!hold) {
    return (
      <section>
        <h1>결제</h1>
        <p className="notice warn">선점 정보를 찾을 수 없습니다. 만료되었거나 다른 브라우저에서 선점한 좌석입니다.</p>
        <Link className="button" to="/">
          공연 목록으로
        </Link>
      </section>
    );
  }

  const seat = layoutQ.data?.seats.find((s) => s[0] === hold.seatId);
  const concert = concertQ.data?.find((c) => c.id === hold.concertId);
  const backToMap = () => navigate(`/concerts/${hold.concertId}`);
  const refreshSeats = () => qc.invalidateQueries({ queryKey: ["seats", hold.concertId] });

  async function pay() {
    for (let attempt = 0; ; attempt++) {
      setPhase({ kind: "paying", attempt });
      try {
        const r = await api.pay(hold!.holdId);
        removeHold(hold!.holdId);
        void refreshSeats();
        void qc.invalidateQueries({ queryKey: ["bookings"] });
        setPhase({ kind: "done", bookingId: r.booking_id });
        return;
      } catch (e) {
        if (!(e instanceof ApiError)) {
          setPhase({ kind: "error", text: describe(e) });
          return;
        }
        if ((e.status === 0 || e.status >= 500) && attempt < RETRIES) {
          await sleep(500);
          continue;
        }
        if (e.status === 402) {
          setPhase({ kind: "failed" });
        } else if (e.status === 409 || e.status === 404) {
          removeHold(hold!.holdId);
          void refreshSeats();
          setPhase({
            kind: "conflict",
            text:
              e.reason === "seat_taken"
                ? "다른 사람이 먼저 결제를 마친 좌석입니다."
                : "선점 시간이 지났거나 선점이 취소되었습니다.",
          });
        } else {
          setPhase({ kind: "error", text: describe(e) });
        }
        return;
      }
    }
  }

  async function cancel() {
    try {
      await api.cancelHold(hold!.holdId);
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 404)) {
        setPhase({ kind: "error", text: `취소하지 못했습니다: ${describe(e)}` });
        return;
      }
    }
    removeHold(hold!.holdId);
    void refreshSeats();
    backToMap();
  }

  const sec = Math.ceil(remaining / 1000);
  return (
    <section className="checkout">
      <h1>결제</h1>
      <div className="card">
        <h2>{concert?.title ?? "공연"}</h2>
        <p>{seat ? seatLabel(seat[1], seat[2], seat[3]) : `좌석 ${hold.seatId}`}</p>
        {concert && <p>{formatPrice(concert.price)}</p>}
        {active || phase.kind === "paying" ? (
          <p className={`countdown${sec <= 30 ? " urgent" : ""}`}>
            남은 시간 {Math.floor(sec / 60)}:{String(sec % 60).padStart(2, "0")}
          </p>
        ) : null}
      </div>

      {phase.kind === "idle" && (
        <div className="actions">
          <button type="button" className="button" onClick={pay}>
            결제하기 (모의 결제)
          </button>
          <button type="button" className="button secondary" onClick={cancel}>
            선점 취소
          </button>
        </div>
      )}
      {phase.kind === "paying" && (
        <p className="notice">결제 중…{phase.attempt > 0 ? ` (응답이 없어 다시 보내는 중 ${phase.attempt}/${RETRIES})` : ""}</p>
      )}
      {phase.kind === "failed" && (
        <div className="actions">
          <p className="notice warn">결제에 실패했습니다. 좌석은 아직 선점되어 있습니다.</p>
          <button type="button" className="button" onClick={pay}>
            다시 시도
          </button>
          <button type="button" className="button secondary" onClick={cancel}>
            선점 취소
          </button>
        </div>
      )}
      {phase.kind === "done" && (
        <div className="actions">
          <p className="notice ok">예매가 확정되었습니다. 예매 번호 {phase.bookingId}</p>
          <Link className="button" to="/bookings">
            예매 내역 보기
          </Link>
        </div>
      )}
      {(phase.kind === "conflict" || phase.kind === "expired") && (
        <div className="actions">
          <p className="notice warn">
            {phase.kind === "expired" ? "선점 시간이 끝났습니다. 좌석이 다시 풀렸습니다." : phase.text}
          </p>
          <button type="button" className="button" onClick={backToMap}>
            좌석 다시 고르기
          </button>
        </div>
      )}
      {phase.kind === "error" && (
        <div className="actions">
          <p className="notice error">{phase.text}</p>
          <button type="button" className="button" onClick={pay}>
            다시 시도
          </button>
          <Link className="button secondary" to="/bookings">
            예매 내역에서 확인
          </Link>
        </div>
      )}
    </section>
  );
}
