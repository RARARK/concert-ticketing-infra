import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router";
import { api, ApiError, fetchSeats, type SeatsData } from "../api";
import { addHold, pruneExpired, useMyHolds } from "../holds";
import { seatLabel } from "../format";
import ErrorNotice, { describe } from "../components/ErrorNotice";
import { isNotAdmitted, useQueueReenter } from "../components/QueueGate";

const POLL_MS = 1500; // 좌석 상태 폴링 (기획서 1~2초, 앱 지시서 4절)

type SeatProps = { id: number; ch: string; mine: boolean; label: string; onPick: (id: number) => void };

// 좌석 1칸. props가 바뀐 좌석만 다시 그린다 (ch: A/H/S, mine: 내 선점). onPick은 참조가 고정돼 있다
const Seat = memo(function Seat({ id, ch, mine, label, onPick }: SeatProps) {
  const cls = mine ? "seat mine" : `seat s-${ch}`;
  const clickable = ch === "A" || mine;
  return (
    <button
      type="button"
      className={cls}
      disabled={!clickable}
      title={label}
      aria-label={`${label} ${mine ? "내 선점" : ch === "A" ? "빈 좌석" : ch === "H" ? "선점됨" : "예매 완료"}`}
      onClick={() => onPick(id)}
    />
  );
});

export default function SeatMap() {
  const concertId = Number(useParams().concertId);
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [message, setMessage] = useState<string | null>(null);
  const reenter = useQueueReenter();

  const layoutQ = useQuery({
    queryKey: ["layout", concertId],
    queryFn: () => api.layout(concertId),
    staleTime: Infinity,
  });
  const seatsQ = useQuery({
    queryKey: ["seats", concertId],
    // 이전 ETag로 If-None-Match → 304면 같은 객체를 돌려받아 다시 그리지 않음
    queryFn: ({ queryKey }) => fetchSeats(concertId, qc.getQueryData<SeatsData>(queryKey)),
    refetchInterval: POLL_MS,
    // 일시적인 끊김은 한 번 더 시도 (403 not_admitted는 다시 줄 서기로 처리하므로 재시도하지 않음)
    retry: (count, e) => count < 1 && !isNotAdmitted(e),
    retryDelay: 500,
  });

  const myHolds = useMyHolds();
  const mySeats = useMemo(
    () => new Map(myHolds.filter((h) => h.concertId === concertId).map((h) => [h.seatId, h.holdId])),
    [myHolds, concertId],
  );
  // 좌석 조회가 403 not_admitted (입장 세션 만료·예매 확정 뒤 퇴장) → 다시 줄 서기
  useEffect(() => {
    if (isNotAdmitted(seatsQ.error)) reenter();
  }, [seatsQ.error, reenter]);
  useEffect(() => {
    const t = setInterval(pruneExpired, 1000);
    return () => clearInterval(t);
  }, []);

  const holdM = useMutation({
    mutationFn: (seatId: number) => api.hold(concertId, seatId),
    onSuccess: (h) => {
      addHold(h);
      void qc.invalidateQueries({ queryKey: ["seats", concertId] });
      navigate(`/checkout/${h.hold_id}`);
    },
    onError: (e) => {
      if (isNotAdmitted(e)) {
        reenter(); // 입장 세션 만료 → 다시 줄 서기
        return;
      }
      if (e instanceof ApiError && e.status === 409) {
        setMessage(e.reason === "sold" ? "이미 예매된 좌석입니다." : "방금 다른 사람이 선점한 좌석입니다.");
      } else {
        setMessage(`선점하지 못했습니다: ${describe(e)}`);
      }
      void qc.invalidateQueries({ queryKey: ["seats", concertId] });
    },
  });

  // onPick 참조를 고정해 좌석 1,000개가 매번 다시 그려지지 않게 한다 (최신 값은 ref로 읽음)
  const latest = useRef({ mySeats, holdM, navigate });
  latest.current = { mySeats, holdM, navigate };
  const onPick = useCallback((seatId: number) => {
    const { mySeats, holdM, navigate } = latest.current;
    const mine = mySeats.get(seatId);
    if (mine) {
      navigate(`/checkout/${mine}`);
      return;
    }
    if (holdM.isPending) return;
    setMessage(null);
    holdM.mutate(seatId); // 클릭 즉시 선점 (앱 지시서 D10)
  }, []);

  // 구역 → 열 → 좌석 (layout 순서 = 상태 문자열 순서)
  const zones = useMemo(() => {
    if (!layoutQ.data) return [];
    const byZone = new Map<string, Map<number, { id: number; index: number; label: string }[]>>();
    layoutQ.data.seats.forEach(([id, zone, row, no], index) => {
      const rows = byZone.get(zone) ?? new Map();
      byZone.set(zone, rows);
      const list = rows.get(row) ?? [];
      rows.set(row, list);
      list.push({ id, index, label: seatLabel(zone, row, no) });
    });
    return [...byZone.entries()].map(([zone, rows]) => ({ zone, rows: [...rows.entries()] }));
  }, [layoutQ.data]);

  if (layoutQ.isPending) return <p className="notice">좌석 배치를 불러오는 중…</p>;
  if (layoutQ.error) return <ErrorNotice error={layoutQ.error} what="좌석 배치" />;

  const status = seatsQ.data?.seats ?? "";
  const count = (ch: string) => [...status].filter((c) => c === ch).length;

  return (
    <section>
      <h1>좌석 선택</h1>
      <div className="legend">
        <span>
          <i className="seat s-A" /> 빈 좌석 {status && count("A")}
        </span>
        <span>
          <i className="seat s-H" /> 선점 {status && count("H")}
        </span>
        <span>
          <i className="seat s-S" /> 예매 완료 {status && count("S")}
        </span>
        <span>
          <i className="seat mine" /> 내 선점 {mySeats.size}
        </span>
        <span className="poll">{seatsQ.isFetching ? "갱신 중" : "1.5초마다 갱신"}</span>
      </div>
      {seatsQ.error && <ErrorNotice error={seatsQ.error} what="좌석 상태" />}
      {message && <p className="notice warn">{message}</p>}
      {holdM.isPending && <p className="notice">선점 중…</p>}
      <div className="stage">STAGE</div>
      <div className="zones">
        {zones.map(({ zone, rows }) => (
          <div key={zone} className="zone">
            <h3>{zone}구역</h3>
            {rows.map(([row, seats]) => (
              <div key={row} className="seat-row">
                <span className="row-no">{row}</span>
                {seats.map((s) => (
                  <Seat
                    key={s.id}
                    id={s.id}
                    ch={status[s.index] ?? "A"}
                    mine={mySeats.has(s.id)}
                    label={s.label}
                    onPick={onPick}
                  />
                ))}
              </div>
            ))}
          </div>
        ))}
      </div>
      <p className="hint">
        좌석을 누르면 바로 선점됩니다. 선점한 좌석은 제한 시간 안에 결제해야 합니다. <Link to="/bookings">예매 내역</Link>
      </p>
    </section>
  );
}
