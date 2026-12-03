import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api";
import { formatDate, formatPrice } from "../format";
import ErrorNotice from "../components/ErrorNotice";

export default function ConcertList() {
  const { data, error, isPending } = useQuery({ queryKey: ["concerts"], queryFn: api.concerts });
  if (isPending) return <p className="notice">불러오는 중…</p>;
  if (error) return <ErrorNotice error={error} what="공연 목록" />;
  return (
    <section>
      <h1>공연</h1>
      <ul className="concerts">
        {data.map((c) => (
          <li key={c.id} className="card">
            <h2>{c.title}</h2>
            <dl>
              <dt>일시</dt>
              <dd>{formatDate(c.starts_at)}</dd>
              <dt>장소</dt>
              <dd>{c.venue}</dd>
              <dt>가격</dt>
              <dd>{formatPrice(c.price)}</dd>
            </dl>
            <Link className="button" to={`/concerts/${c.id}`}>
              좌석 선택
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}
