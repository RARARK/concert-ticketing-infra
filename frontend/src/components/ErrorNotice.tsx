import { ApiError } from "../api";

export function describe(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 0) return "서버 응답을 받지 못했습니다";
    if (error.status === 503) return "일시적으로 처리할 수 없습니다 (503)";
    return `요청 실패 (${error.status})`;
  }
  return "알 수 없는 오류";
}

export default function ErrorNotice({ error, what }: { error: unknown; what: string }) {
  return (
    <p className="notice error">
      {what}을(를) 불러오지 못했습니다: {describe(error)}
    </p>
  );
}
