import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api";
import { formatDate, seatLabel } from "../format";
import ErrorNotice from "../components/ErrorNotice";

export default function Bookings() {
  const { data, error, isPending } = useQuery({ queryKey: ["bookings"], queryFn: api.bookings, staleTime: 0 });
  if (isPending) return <p className="notice">불러오는 중…</p>;
  if (error) return <ErrorNotice error={error} what="예매 내역" />;
  return (
    <section>
      <h1>예매 내역</h1>
      {data.length === 0 ? (
        <p className="notice">
          예매 내역이 없습니다. <Link to="/">공연 보러 가기</Link>
        </p>
      ) : (
        <table className="bookings">
          <thead>
            <tr>
              <th>예매 번호</th>
              <th>공연</th>
              <th>일시</th>
              <th>좌석</th>
              <th>예매 시각</th>
            </tr>
          </thead>
          <tbody>
            {data.map((b) => (
              <tr key={b.booking_id}>
                <td>{b.booking_id}</td>
                <td>
                  {b.title} <small>({b.venue})</small>
                </td>
                <td>{formatDate(b.starts_at)}</td>
                <td>{seatLabel(b.zone, b.row, b.no)}</td>
                <td>{formatDate(b.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="hint">예매 내역은 이 브라우저의 사용자 ID 기준입니다 (로그인 없음).</p>
    </section>
  );
}
