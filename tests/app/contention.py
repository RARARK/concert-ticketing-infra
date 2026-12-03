"""동시 선점 경합 시험 (지시서 5절, 4단계 측정에서 재사용).

같은 좌석에 사용자 N명이 동시에 선점(POST /api/holds)을 보낸 뒤, 선점에 성공한 사람 모두가 동시에 결제한다.
표준 라이브러리만 사용 (스레드 + Barrier로 동시에 출발).

기대 (지시서 5절)
- LOCK_MODE=redis: 선점 성공 정확히 1
- LOCK_MODE=none : 선점 성공 1 이상 (실측값 기록)
- 두 모드 모두 확정된 예매는 최대 1건 (DB 유니크 제약)

실행 예:
  python tests/app/contention.py --base-url http://127.0.0.1:8000 --n 200
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from apiclient import call, free_seats, new_user, seat_status  # noqa: E402


def burst(n: int, fn):
    """n개의 작업을 Barrier로 맞춰 동시에 출발시킨다."""
    barrier = threading.Barrier(n)

    def run(i):
        barrier.wait()
        t0 = time.perf_counter()
        r = fn(i)
        return r, time.perf_counter() - t0

    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(run, range(n)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--concert", type=int, default=1)
    ap.add_argument("--seat", type=int, default=0, help="0이면 빈 좌석 하나를 무작위로 고른다")
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--no-pay", action="store_true", help="선점만 시험")
    ap.add_argument("--timeout", type=float, default=10.0)
    args = ap.parse_args()
    base = args.base_url

    version = call(base, "GET", "/api/version").json()
    seat = args.seat or random.choice(free_seats(base, args.concert))
    users = [new_user() for _ in range(args.n)]

    holds = burst(
        args.n,
        lambda i: call(base, "POST", "/api/holds", users[i], {"concert_id": args.concert, "seat_id": seat},
                       timeout=args.timeout),
    )
    hold_codes = Counter(r.status for r, _ in holds)
    winners = [(i, r.json()["hold_id"]) for i, (r, _) in enumerate(holds) if r.status == 201]

    pay_codes: Counter = Counter()
    booking_ids: set = set()
    if winners and not args.no_pay:
        pays = burst(
            len(winners),
            lambda k: call(base, "POST", "/api/payments", users[winners[k][0]], {"hold_id": winners[k][1]},
                           timeout=args.timeout),
        )
        pay_codes = Counter(r.status for r, _ in pays)
        booking_ids = {r.json()["booking_id"] for r, _ in pays if r.status in (200, 201)}

    # 확정 건수는 사용자별 내역으로 다시 센다 (응답만 믿지 않음)
    confirmed = 0
    if not args.no_pay:
        for i, _ in winners:
            confirmed += sum(1 for b in call(base, "GET", "/api/bookings", users[i]).json() if b["seat_id"] == seat)

    lat = sorted(t for _, t in holds)
    result = {
        "flags": version.get("flags"),
        "node": version.get("node"),
        "seat_id": seat,
        "n": args.n,
        "hold_status": dict(sorted(hold_codes.items())),
        "hold_success": hold_codes.get(201, 0),
        "hold_latency_ms": {
            "p50": round(lat[len(lat) // 2] * 1000, 1),
            "p95": round(lat[int(len(lat) * 0.95) - 1] * 1000, 1),
            "max": round(lat[-1] * 1000, 1),
        },
        "payment_status": dict(sorted(pay_codes.items())),
        "booking_ids": sorted(booking_ids),
        "confirmed_bookings_for_seat": confirmed,
        "seat_state_after": seat_status(base, args.concert)[seat - 1],
    }
    print(json.dumps(result, ensure_ascii=False))

    ok = confirmed <= 1
    if (result["flags"] or {}).get("lock_mode") == "redis":
        ok = ok and result["hold_success"] == 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
