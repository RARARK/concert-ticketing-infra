"""대기열 (5단계 지시서 3절, 10절 결정 1·2·3·8).

혼합형: 동시 입장 상한(QUEUE_CAPACITY) + 입장 속도 상한(QUEUE_RATE_PER_SEC, 토큰 버킷).
따로 도는 입장 담당 프로세스 없이, 줄 서기·상태 확인 요청마다 Lua 1회로 입장을 처리한다
→ 어느 worker·web에서 실행해도 같은 결과, FIFO가 구조적으로 보장된다.

키 (공연별):
- queue:{cid}:seq     INCR 순번
- queue:{cid}:wait    ZSET member=user_id, score=순번 (대기 줄)
- queue:{cid}:active  ZSET member=user_id, score=입장 만료 시각 ms (입장한 사용자)
- queue:{cid}:rate    HASH tokens, ts (토큰 버킷), clock (마지막으로 쓴 시각: 단조 증가 보정)
- queue:{cid}:joined  HASH user_id → 줄 선 시각 ms (대기 시간 계산용, 입장 시 HDEL)
- queue:{cid}:soldout 매진 표시 (확정 예매 수 = 좌석 수일 때 앱이 SET)

시각은 모두 Lua 안의 redis.call('TIME') (web 간 시계 차이 배제, 결정 1).
입장 처리 Lua는 TIME이 뒤로 가도 이전에 쓴 시각보다 작아지지 않게 max(TIME, clock)을 쓴다:
로컬 Docker Desktop에서 Redis TIME이 90초에 7번, 최대 826ms 뒤로 가는 것을 확인했고(VM 시계 보정),
그대로 두면 admitted_at_ms 순서가 입장 순서와 달라져 공정성 집계가 거짓 위반을 센다.
admitted_at_ms = active 점수(만료 시각) − 세션 길이: 측정 중 QUEUE_SESSION_SECONDS를 바꾸지 않는다는 전제.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from redis.asyncio import Redis

# KEYS: seq, wait, active, rate, joined, soldout
# ARGV: mode(enter|status), user, capacity, rate_per_sec, session_ms
# 반환: {state, position, join_seq, admitted_at_ms, waiting, active, wait_ms...}  (없는 값은 -1)
_ADMIT = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
-- 단조 증가 보정: Redis 시계가 뒤로 가도 이전 호출보다 작은 시각을 쓰지 않는다
local last = tonumber(redis.call('HGET', KEYS[4], 'clock'))
if last and last > now then now = last else redis.call('HSET', KEYS[4], 'clock', now) end
local mode, user = ARGV[1], ARGV[2]
local cap, rate, session = tonumber(ARGV[3]), tonumber(ARGV[4]), tonumber(ARGV[5])

-- 1. 만료된 입장자 제거
redis.call('ZREMRANGEBYSCORE', KEYS[3], '-inf', now)
local soldout = redis.call('EXISTS', KEYS[6]) == 1

-- 줄 서기 (enter). 이미 줄에 있거나 입장했으면 순번을 새로 받지 않는다 (멱등)
local new_seq = -1
if mode == 'enter' and not soldout then
  if not redis.call('ZSCORE', KEYS[3], user) then
    local s = redis.call('ZSCORE', KEYS[2], user)
    if s then
      new_seq = tonumber(s)
    else
      new_seq = redis.call('INCR', KEYS[1])
      redis.call('ZADD', KEYS[2], new_seq, user)
      redis.call('HSET', KEYS[5], user, now)
    end
  end
end

-- 2~4. 빈자리 · 토큰 버킷 → wait 앞에서 min(빈자리, 허용 수)명 입장
local waits = {}
if not soldout then
  local free = cap - redis.call('ZCARD', KEYS[3])
  if free > 0 and redis.call('ZCARD', KEYS[2]) > 0 then
    local b = redis.call('HMGET', KEYS[4], 'tokens', 'ts')
    local tokens, ts = tonumber(b[1]), tonumber(b[2])
    if not tokens or not ts then tokens, ts = rate, now end
    tokens = math.min(rate, tokens + math.max(0, now - ts) * rate / 1000)
    local n = math.min(free, math.floor(tokens))
    if n > 0 then
      local batch = redis.call('ZRANGE', KEYS[2], 0, n - 1)
      for _, u in ipairs(batch) do
        redis.call('ZADD', KEYS[3], now + session, u)
        local j = redis.call('HGET', KEYS[5], u)
        if j then
          waits[#waits + 1] = now - tonumber(j)
          redis.call('HDEL', KEYS[5], u)
        end
      end
      redis.call('ZREMRANGEBYRANK', KEYS[2], 0, #batch - 1)
      tokens = tokens - #batch
    end
    redis.call('HSET', KEYS[4], 'tokens', tostring(tokens), 'ts', now)
  end
end

-- 5. 요청자 상태
local state, pos, seq, adm = 'none', -1, new_seq, -1
local exp = redis.call('ZSCORE', KEYS[3], user)
if exp then
  state, adm = 'admitted', tonumber(exp) - session
else
  local s = redis.call('ZSCORE', KEYS[2], user)
  if s then
    if soldout then
      -- 매진: 더 기다리지 않게 줄에서 뺀다
      redis.call('ZREM', KEYS[2], user)
      redis.call('HDEL', KEYS[5], user)
      state, seq = 'soldout', tonumber(s)
    else
      state, seq, pos = 'waiting', tonumber(s), redis.call('ZRANK', KEYS[2], user) + 1
    end
  elseif soldout then
    state = 'soldout'
  end
end

local out = {state, pos, seq, adm, redis.call('ZCARD', KEYS[2]), redis.call('ZCARD', KEYS[3])}
for _, w in ipairs(waits) do out[#out + 1] = w end
return out
"""

# KEYS: active / ARGV: user → 1(입장, 만료 전) / 0
_CHECK = """
local s = redis.call('ZSCORE', KEYS[1], ARGV[1])
if not s then return 0 end
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
if tonumber(s) > now then return 1 end
return 0
"""


def keys(concert_id: int) -> dict[str, str]:
    p = f"queue:{concert_id}:"
    return {k: p + k for k in ("seq", "wait", "active", "rate", "joined", "soldout")}


@dataclass(frozen=True)
class QueueStatus:
    state: str  # waiting | admitted | soldout | none(줄에 없음)
    position: int | None
    join_seq: int | None
    admitted_at_ms: int | None
    waiting: int
    active: int
    admitted_wait_ms: tuple[int, ...] = field(default=())  # 이번 호출에서 입장시킨 사용자들의 대기 시간

    def body(self, poll_seconds: int) -> dict:
        return {
            "state": self.state,
            "position": self.position,
            "join_seq": self.join_seq,
            "admitted_at_ms": self.admitted_at_ms,
            "poll_seconds": poll_seconds,
        }


def _opt(v) -> int | None:
    v = int(v)
    return None if v < 0 else v


class QueueStore:
    def __init__(self, redis: Redis, capacity: int, rate_per_sec: int, session_seconds: int):
        self.redis = redis
        self.capacity = capacity
        self.rate = rate_per_sec
        self.session_ms = session_seconds * 1000
        self._admit = redis.register_script(_ADMIT)
        self._check = redis.register_script(_CHECK)

    async def _run(self, mode: str, concert_id: int, user: str) -> QueueStatus:
        k = keys(concert_id)
        r = await self._admit(
            keys=[k["seq"], k["wait"], k["active"], k["rate"], k["joined"], k["soldout"]],
            args=[mode, user, self.capacity, self.rate, self.session_ms],
        )
        return QueueStatus(
            state=str(r[0]),
            position=_opt(r[1]),
            join_seq=_opt(r[2]),
            admitted_at_ms=_opt(r[3]),
            waiting=int(r[4]),
            active=int(r[5]),
            admitted_wait_ms=tuple(int(x) for x in r[6:]),
        )

    async def enter(self, concert_id: int, user: str) -> QueueStatus:
        return await self._run("enter", concert_id, user)

    async def status(self, concert_id: int, user: str) -> QueueStatus:
        return await self._run("status", concert_id, user)

    async def is_admitted(self, concert_id: int, user: str) -> bool:
        return bool(await self._check(keys=[keys(concert_id)["active"]], args=[user]))

    async def leave(self, concert_id: int, user: str) -> None:
        """예매 확정 시 즉시 퇴장 (자리 반환)."""
        await self.redis.zrem(keys(concert_id)["active"], user)

    async def mark_soldout(self, concert_id: int) -> None:
        await self.redis.set(keys(concert_id)["soldout"], "1")
