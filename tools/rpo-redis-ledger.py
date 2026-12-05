"""S1 Redis 장부 (S1 지시서 3-2) — 초안. 앱 컨테이너 안에서 실행한다 (앱과 같은 redis-py·같은 연결 설정).

    sudo docker exec -i app python - write <실험ID> [초=180] [건/초=50] [동시=4] < rpo-redis-ledger.py > <실험ID>.redisledger.csv
    sudo docker exec -i app python - check <실험ID> < rpo-redis-ledger.py

연결은 앱 코드(ticketing.config.load_settings + ticketing.redisconn.create_redis)를 그대로 쓴다:
Sentinel 모드, 마스터 이름, 비밀번호, 타임아웃 1초, 재시도 0, 풀 64가 앱과 같다. 비밀번호는 컨테이너 환경변수에서만 읽고 출력하지 않는다.

write: SET rpo:<ID>:<n> 1 EX 3600 를 일정 속도로 (동시 작업 여러 개가 n을 나눠 씀). 한 줄 = 한 시도
    w,<ts_ms>,<n>,<결과>,<ms>      결과 = ok 또는 예외 클래스 이름 (ReadOnlyError, ConnectionError, TimeoutError …)
    m,<ts_ms>,<마스터 ip:port>       1초마다 Sentinel에 물은 현재 마스터 (어느 쪽으로 쓰고 있었는지의 보조 근거)
  ok 응답을 받은 n만 "확정 알림을 받은 쓰기"다.
check: 지금 마스터에 있는 rpo:<ID>:* 의 n을 범위로 출력한다 ("n a-b c-d …"). PC 쪽에서 장부의 ok n과 비교해
  "ok를 받았는데 없는 n" = Redis 페일오버 RPO (scenarios/S1-failure/run_redis_case.sh가 계산).
  SCAN 사용 (KEYS는 막혀 있음). 키는 1시간 뒤 스스로 사라진다.

확인 필요 (앱 세션 답변 stage6-app-result.md 반영 전): 앱 요청 경로와 같은 풀 동작인지. 앱이 완화(예: 전환 감지 뒤 풀 비우기)를
넣으면 이 도구도 같은 함수를 쓰도록 맞춘다.
"""
import asyncio
import os
import re
import sys
import time

from ticketing.config import load_settings
from ticketing.redisconn import create_redis

ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")


def now_ms() -> int:
    return int(time.time() * 1000)


def out(*cols) -> None:
    sys.stdout.write(",".join(str(c) for c in cols) + "\n")
    sys.stdout.flush()


async def write(run: str, seconds: int, rate: float, conc: int) -> None:
    h = create_redis(load_settings(os.environ))
    r = h.client
    deadline = time.time() + seconds
    stats = {"ok": 0, "err": 0}

    async def task(k: int) -> None:
        interval = conc / rate
        nxt = time.time()
        n = k
        while time.time() < deadline:
            wait = nxt - time.time()
            if wait > 0:
                await asyncio.sleep(wait)
            nxt = max(nxt + interval, time.time())
            t0 = now_ms()
            try:
                await r.set(f"rpo:{run}:{n}", 1, ex=3600)
                res = "ok"
                stats["ok"] += 1
            except Exception as e:  # 실패 종류만 남긴다 (메시지에 주소가 들어갈 수 있음)
                res = type(e).__name__
                stats["err"] += 1
            t1 = now_ms()
            out("w", t1, n, res, t1 - t0)
            n += conc

    async def watch_master() -> None:
        while time.time() < deadline:
            try:
                ip, port = await h.sentinel.discover_master(load_settings(os.environ).redis_sentinel_master)
                out("m", now_ms(), f"{ip}:{port}")
            except Exception as e:
                out("m", now_ms(), type(e).__name__)
            await asyncio.sleep(1)

    print(f"# start {now_ms()} run={run} seconds={seconds} rate={rate} conc={conc}", file=sys.stderr, flush=True)
    jobs = [task(k) for k in range(conc)]
    if h.sentinel is not None:
        jobs.append(watch_master())
    await asyncio.gather(*jobs)
    print(f"# end {now_ms()} ok={stats['ok']} err={stats['err']}", file=sys.stderr, flush=True)
    await h.aclose()


def ranges(ns):
    ns = sorted(ns)
    outl = []
    i = 0
    while i < len(ns):
        j = i
        while j + 1 < len(ns) and ns[j + 1] == ns[j] + 1:
            j += 1
        outl.append(f"{ns[i]}-{ns[j]}" if j > i else str(ns[i]))
        i = j + 1
    return outl


async def check(run: str) -> None:
    h = create_redis(load_settings(os.environ))
    prefix = f"rpo:{run}:"
    ns = []
    async for k in h.client.scan_iter(match=prefix + "*", count=1000):
        tail = k[len(prefix):]
        if tail.isdigit():
            ns.append(int(tail))
    print(f"# check {now_ms()} present={len(ns)}", file=sys.stderr, flush=True)
    print("n " + " ".join(ranges(ns)))
    await h.aclose()


def main() -> None:
    a = sys.argv[1:]
    if len(a) < 2 or a[0] not in ("write", "check") or not ID_RE.match(a[1]):
        sys.exit("사용: write <ID> [초] [건/초] [동시] | check <ID>")
    if a[0] == "write":
        seconds = int(a[2]) if len(a) > 2 else 180
        rate = float(a[3]) if len(a) > 3 else 50.0
        conc = int(a[4]) if len(a) > 4 else 4
        if not (1 <= seconds <= 3600 and 0 < rate <= 500 and 1 <= conc <= 32):
            sys.exit("초 1~3600, 건/초 0~500, 동시 1~32")
        asyncio.run(write(a[1], seconds, rate, conc))
    else:
        asyncio.run(check(a[1]))


if __name__ == "__main__":
    main()
