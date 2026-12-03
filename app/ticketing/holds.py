"""좌석 선점 (지시서 3-4, 1-1절 D5).

키 두 개 (같은 TTL):
- 좌석 키 `hold:{concert}:{seat}` = hold_id → 좌석 상태 문자열의 H
- 선점 키 `holdinfo:{hold_id}` = 좌석·사용자 (JSON) → 결제 때 본인 확인

LOCK_MODE
- none  (개선 전): 좌석 키를 GET으로 읽고 비었으면 SET EX. 두 단계 사이에 다른 요청이 끼어들 수 있다.
          인위적인 지연은 넣지 않는다 (실제 경합으로만 재현). 여러 명이 선점에 "성공"하면 각자 holdinfo를 갖고
          결제까지 가서 DB 유니크 제약에 걸린다 → "중복 선점"과 "결제 단계 실패"가 측정 대상
- redis (개선 후): `SET 좌석키 hold_id NX EX ttl` 한 번 (원자 연산) → 정확히 1명

두 모드 모두 Redis 왕복 2회(none: GET + SET 2개 파이프라인 / redis: SET NX + SET)로 맞춰 비교가 공정하게 한다.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from redis.asyncio import Redis

from .seats import hold_key

# 값이 내 hold_id일 때만 좌석 키를 지운다 (남의 선점을 지우지 않음, D5)
_COMPARE_AND_DELETE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""


def info_key(hold_id: str) -> str:
    return f"holdinfo:{hold_id}"


@dataclass(frozen=True)
class Hold:
    hold_id: str
    concert_id: int
    seat_id: int
    user_id: str
    expires_at: str

    def to_json(self) -> str:
        return json.dumps(self.__dict__, separators=(",", ":"))

    @staticmethod
    def from_json(raw: str) -> "Hold":
        return Hold(**json.loads(raw))


class HoldStore:
    def __init__(self, redis: Redis, lock_mode: str, ttl_seconds: int):
        self.redis = redis
        self.lock_mode = lock_mode
        self.ttl = ttl_seconds
        self._cad = redis.register_script(_COMPARE_AND_DELETE)

    async def acquire(self, concert_id: int, seat_id: int, user_id: str) -> Hold | None:
        """선점 성공이면 Hold, 이미 선점돼 있으면 None."""
        hold_id = str(uuid.uuid4())
        expires = datetime.now(timezone.utc) + timedelta(seconds=self.ttl)
        hold = Hold(hold_id, concert_id, seat_id, user_id, expires.isoformat(timespec="milliseconds"))
        seat_key = hold_key(concert_id, seat_id)

        if self.lock_mode == "redis":
            ok = await self.redis.set(seat_key, hold_id, nx=True, ex=self.ttl)
            if not ok:
                return None
            await self.redis.set(info_key(hold_id), hold.to_json(), ex=self.ttl)
            return hold

        # none: 읽고(GET) → 쓴다(SET). 원자적이지 않음 (개선 전)
        if await self.redis.get(seat_key) is not None:
            return None
        pipe = self.redis.pipeline(transaction=False)
        pipe.set(seat_key, hold_id, ex=self.ttl)
        pipe.set(info_key(hold_id), hold.to_json(), ex=self.ttl)
        await pipe.execute()
        return hold

    async def get(self, hold_id: str) -> Hold | None:
        raw = await self.redis.get(info_key(hold_id))
        return Hold.from_json(raw) if raw else None

    async def release(self, hold: Hold) -> None:
        """선점 키 삭제 + 좌석 키는 값이 내 hold_id일 때만 삭제."""
        await self.redis.delete(info_key(hold.hold_id))
        await self._cad(keys=[hold_key(hold.concert_id, hold.seat_id)], args=[hold.hold_id])
