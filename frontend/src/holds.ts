// 내 선점 목록 (앱 지시서 D7): 서버 상태 문자열의 H에는 소유자가 없으므로 선점 응답을 localStorage에 둔다.
// 마감 시각은 서버 시계(expires_at) 대신 "받은 시각 + ttl_seconds"로 계산한다 (PC 시계가 틀려도 카운트다운이 맞음).
import { useSyncExternalStore } from "react";
import type { HoldResponse } from "./api";

export type MyHold = { holdId: string; concertId: number; seatId: number; deadline: number };

const KEY = "ticketing.holds";
const listeners = new Set<() => void>();
let snapshot: MyHold[] = load();

function load(): MyHold[] {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "[]") as MyHold[];
    return raw.filter((h) => h.deadline > Date.now());
  } catch {
    return [];
  }
}

function save(next: MyHold[]) {
  snapshot = next;
  localStorage.setItem(KEY, JSON.stringify(next));
  listeners.forEach((l) => l());
}

export function addHold(h: HoldResponse) {
  save([
    ...snapshot.filter((x) => x.holdId !== h.hold_id),
    { holdId: h.hold_id, concertId: h.concert_id, seatId: h.seat_id, deadline: Date.now() + h.ttl_seconds * 1000 },
  ]);
}

export function removeHold(holdId: string) {
  if (snapshot.some((h) => h.holdId === holdId)) save(snapshot.filter((h) => h.holdId !== holdId));
}

export function pruneExpired() {
  const now = Date.now();
  if (snapshot.some((h) => h.deadline <= now)) save(snapshot.filter((h) => h.deadline > now));
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useMyHolds(): MyHold[] {
  return useSyncExternalStore(subscribe, () => snapshot);
}
