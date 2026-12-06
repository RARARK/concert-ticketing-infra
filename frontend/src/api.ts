// API 클라이언트. 같은 출처의 /api를 부른다 (CORS 불필요, 앱 지시서 2절)
import { getUserId } from "./user";

export class ApiError extends Error {
  status: number;
  body: unknown;
  constructor(status: number, body: unknown) {
    super(`HTTP ${status}`);
    this.status = status;
    this.body = body;
  }
  get reason(): string | undefined {
    const b = this.body as { reason?: string } | null;
    return b && typeof b === "object" ? b.reason : undefined;
  }
}

const TIMEOUT_MS = 5000;

async function request<T>(method: string, path: string, body?: unknown): Promise<{ status: number; data: T }> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers: {
        Accept: "application/json",
        "X-User-Id": getUserId(),
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: ctrl.signal,
      cache: "no-store",
    });
  } catch {
    // 네트워크 오류·타임아웃: 응답을 받지 못함 (status 0)
    throw new ApiError(0, null);
  } finally {
    clearTimeout(timer);
  }
  const text = res.status === 204 ? "" : await res.text();
  const data = text ? (JSON.parse(text) as unknown) : null;
  if (!res.ok) throw new ApiError(res.status, data);
  return { status: res.status, data: data as T };
}

export type Concert = { id: number; title: string; venue: string; starts_at: string; price: number };
export type Layout = { concert_id: number; zones: string[]; seats: [number, string, number, number][] };
export type SeatsData = { etag: string; seats: string };
export type HoldResponse = {
  hold_id: string;
  concert_id: number;
  seat_id: number;
  expires_at: string;
  ttl_seconds: number;
};
export type Booking = {
  booking_id: number;
  concert_id: number;
  title: string;
  venue: string;
  starts_at: string;
  seat_id: number;
  zone: string;
  row: number;
  no: number;
  created_at: string;
};
export type VersionInfo = {
  version: string;
  node: string;
  flags?: { lock_mode: string; cache_enabled: boolean; queue_enabled: boolean };
};

// 대기열 상태 (앱 queue.py QueueStatus.body). position은 대기 순번(1부터), 대기 중일 때만 값이 있다.
// 대기열이 꺼진 구성에서는 서버가 바로 admitted로 답한다
export type QueueState = {
  state: "waiting" | "admitted" | "soldout";
  position: number | null;
  poll_seconds: number;
};

export const api = {
  version: async () => (await request<VersionInfo>("GET", "/api/version")).data,
  queueEnter: async (concertId: number) =>
    (await request<QueueState>("POST", `/api/queue/${concertId}/enter`)).data,
  queueStatus: async (concertId: number) =>
    (await request<QueueState>("GET", `/api/queue/${concertId}/status`)).data,
  concerts: async () => (await request<Concert[]>("GET", "/api/concerts")).data,
  layout: async (concertId: number) => (await request<Layout>("GET", `/api/concerts/${concertId}/layout`)).data,
  hold: async (concertId: number, seatId: number) =>
    (await request<HoldResponse>("POST", "/api/holds", { concert_id: concertId, seat_id: seatId })).data,
  cancelHold: async (holdId: string) => {
    await request<null>("DELETE", `/api/holds/${holdId}`);
  },
  pay: async (holdId: string) =>
    (await request<{ booking_id: number; already_booked?: boolean }>("POST", "/api/payments", { hold_id: holdId }))
      .data,
  bookings: async () => (await request<Booking[]>("GET", "/api/bookings")).data,
};

/**
 * 좌석 상태 (압축 문자열). 이전 ETag를 If-None-Match로 보내고, 304면 이전 객체를 그대로 돌려준다
 * → TanStack Query가 같은 참조를 받아 화면을 다시 그리지 않는다.
 */
export async function fetchSeats(concertId: number, prev: SeatsData | undefined): Promise<SeatsData> {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch(`/api/concerts/${concertId}/seats`, {
      // X-User-Id: 대기열을 켜면 서버가 입장한 사용자인지 확인한다 (없으면 403 not_admitted)
      headers: {
        Accept: "application/json",
        "X-User-Id": getUserId(),
        ...(prev ? { "If-None-Match": `"${prev.etag}"` } : {}),
      },
      cache: "no-store",
      signal: ctrl.signal,
    });
  } catch {
    throw new ApiError(0, null);
  } finally {
    clearTimeout(timer);
  }
  if (res.status === 304 && prev) return prev;
  if (!res.ok) throw new ApiError(res.status, await res.json().catch(() => null));
  const body = (await res.json()) as { version: string; seats: string };
  return { etag: body.version, seats: body.seats };
}
