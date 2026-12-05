#!/usr/bin/env python3
"""S1 DB 장부 (S1 지시서 3-2): 결제 확정 응답을 받은 booking_id를 기록한다. 표준 라이브러리만 (loadgen에서 실행).

예매 1건마다 새 사용자(UUID)로: 줄 서기(enter) → 입장할 때까지 상태 확인 → hold → pay.
(예매가 확정되면 그 사용자는 대기열 입장자에서 빠지므로 매번 새로 줄 선다. 대기열은 공연별이라 공연 1의 L0와 경쟁하지 않는다)
좌석은 큰 시드(tools/seed-large.sh)의 빈 좌석: 공연 c(2~101)의 번호 s 중 (7s + c) mod 10 >= 7, 좌석 id = (c-1)*1000 + s.
409(이미 선점·예매)·그 밖 실패는 기록하고 다음 좌석으로 간다. 결제 응답이 없거나 실패한 건은 "확정 알림을 받지 않은 것"이라
장부에 넣지 않는다 (RPO 정의: 확정 응답을 받았는데 새 프라이머리에 없는 예매).

사용: db_ledger.py --base http://<LB> --out ledger.csv [--rate 1.0] [--workers 2] [--duration 600] [--concerts 2-101] [--hold-only]
출력 CSV (한 줄 = 한 요청): ts_ms,worker,step,code,concert,seat,booking_id,ms,hold_id
  step = enter|status|hold|pay. 결제 성공은 code 201(또는 200 already_booked)이고 booking_id가 채워진다
끝나면 요약(단계별 코드 수, 확정 수, 첫·마지막 실패와 실패 뒤 첫 결제 성공 시각)을 표준 출력에 쓴다.
응답 본문·사용자 ID는 기록하지 않는다.

--hold-only (선점 장부, 앱 세션 결과 2-3): 결제하지 않고 선점 201의 hold_id만 기록한다. Redis 페일오버 때
실제 앱 경로(gunicorn worker의 연결 풀)로 간 선점이 새 마스터에 남았는지를 `db_ledger.sh verify-holds`로 본다
(hold:{공연}:{좌석} == hold_id). 선점은 HOLD_TTL(기본 300초) 뒤 스스로 풀린다.
"""
import argparse
import csv
import json
import signal
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter

STOP = threading.Event()


def now_ms():
    return int(time.time() * 1000)


def call(base, method, path, user, body=None, timeout=3.0):
    h = {"Accept": "application/json", "X-User-Id": user}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception:  # 타임아웃·연결 실패
        return 0, b""


def free_seats(concerts):
    for c in concerts:
        for s in range(1, 1001):
            if (7 * s + c) % 10 >= 7:
                yield c, (c - 1) * 1000 + s


class Writer:
    def __init__(self, path):
        self.f = open(path, "w", newline="", encoding="utf-8")
        self.w = csv.writer(self.f)
        self.w.writerow(["ts_ms", "worker", "step", "code", "concert", "seat", "booking_id", "ms", "hold_id"])
        self.lock = threading.Lock()
        self.rows = []

    def add(self, *row):
        with self.lock:
            self.w.writerow(row)
            self.f.flush()
            self.rows.append(row)


def timed(wr, wid, step, concert, seat, base, method, path, user, body=None):
    t0 = now_ms()
    code, raw = call(base, method, path, user, body)
    t1 = now_ms()
    js = {}
    if raw:
        try:
            js = json.loads(raw)
        except ValueError:
            js = {}
    bid = js.get("booking_id", "") if step == "pay" and code in (200, 201) else ""
    hid = js.get("hold_id", "") if step == "hold" and code == 201 else ""
    wr.add(t1, wid, step, code, concert, seat, bid, t1 - t0, hid)
    return code, js


def worker(wid, seats, base, interval, wr, deadline, hold_only):
    nxt = time.time()
    for concert, seat in seats:
        if STOP.is_set() or time.time() >= deadline:
            return
        # 일정 간격 (늦어지면 몰아서 보내지 않는다)
        wait = nxt - time.time()
        if wait > 0:
            time.sleep(wait)
        nxt = max(nxt + interval, time.time())
        user = str(uuid.uuid4())
        code, js = timed(wr, wid, "enter", concert, seat, base, "POST", f"/api/queue/{concert}/enter", user)
        if code != 200:
            continue
        admitted = js.get("state") == "admitted"
        t_end = time.time() + 10
        while not admitted and time.time() < t_end and not STOP.is_set():
            time.sleep(0.2)  # 시험 도구라 앱 안내(poll_seconds)보다 자주 본다
            code, js = timed(wr, wid, "status", concert, seat, base, "GET", f"/api/queue/{concert}/status", user)
            admitted = code == 200 and js.get("state") == "admitted"
            if code not in (200,):
                break
        if not admitted:
            continue
        code, js = timed(wr, wid, "hold", concert, seat, base, "POST", "/api/holds", user,
                         {"concert_id": concert, "seat_id": seat})
        if code != 201 or hold_only:
            continue
        timed(wr, wid, "pay", concert, seat, base, "POST", "/api/payments", user, {"hold_id": js["hold_id"]})


def summary(rows, hold_only=False):
    by = Counter((r[2], r[3]) for r in rows)
    print("단계별 응답 코드 (0 = 타임아웃·연결 실패):")
    for (step, code), n in sorted(by.items()):
        print(f"  {step:<6} {code}: {n}")
    pays = [r for r in rows if r[2] == "pay" and r[6] != ""]
    print(f"확정(booking_id 받음): {len(pays)}건")
    print(f"선점 성공(hold_id 받음): {sum(1 for r in rows if r[8])}건")
    bad = [r for r in rows if r[3] == 0 or r[3] >= 500]
    if bad:
        first, last = bad[0][0], bad[-1][0]
        okrows = [r for r in rows if r[8]] if hold_only else pays
        what = "선점" if hold_only else "결제"
        after = next((r[0] for r in okrows if r[0] > last), None)
        print(f"실패(0·5xx): {len(bad)}건, 첫 {first}, 마지막 {last}"
              + (f", 마지막 실패 뒤 첫 {what} 성공 {after} (+{after - last} ms)" if after else f", 그 뒤 {what} 성공 없음"))
    else:
        print("실패(0·5xx): 0건")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--rate", type=float, default=1.0, help="전체 예매 시도 속도(건/초)")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--duration", type=int, default=600)
    ap.add_argument("--concerts", default="2-101")
    ap.add_argument("--hold-only", action="store_true", help="결제하지 않고 선점 hold_id만 기록")
    a = ap.parse_args()
    lo, hi = (int(x) for x in a.concerts.split("-"))
    if not (2 <= lo <= hi) or a.workers < 1 or a.rate <= 0:
        ap.error("--concerts 2 이상 범위, --workers ≥ 1, --rate > 0")
    concerts = list(range(lo, hi + 1))
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    signal.signal(signal.SIGINT, lambda *_: STOP.set())
    wr = Writer(a.out)
    deadline = time.time() + a.duration
    # 공연을 worker별로 나눠 서로 같은 좌석을 잡지 않게 한다
    parts = [concerts[i::a.workers] for i in range(a.workers)]
    ts = [threading.Thread(target=worker, args=(i, free_seats(p), a.base.rstrip("/"), a.workers / a.rate, wr, deadline, a.hold_only),
                           daemon=True) for i, p in enumerate(parts) if p]
    print(f"장부 시작 {now_ms()} rate={a.rate}/s workers={len(ts)} duration={a.duration}s hold_only={a.hold_only} → {a.out}", flush=True)
    for t in ts:
        t.start()
    while any(t.is_alive() for t in ts):
        time.sleep(0.5)
    print(f"장부 끝 {now_ms()}")
    summary(wr.rows, a.hold_only)


if __name__ == "__main__":
    main()
