#!/usr/bin/env python3
"""Redis 장부 대조 (S1 지시서 3-2). run_redis_case.sh가 부른다. 표준 라이브러리만.

사용: redis_ledger_report.py <장부.csv> <check 결과 파일> [--inject <epoch ms>]
  장부: tools/rpo-redis-ledger.py write 출력 (w,ts,n,결과,ms / m,ts,마스터)
  check 결과: "n 0-155 157 …" 한 줄 (rpo-redis-ledger.py check 출력)
출력: 시도·ok·실패(종류별), 실패 구간(주입 기준 +ms), ok를 받았는데 지금 마스터에 없는 n(= 잃은 쓰기)과 그 시각 폭,
      Sentinel이 알려 준 마스터가 바뀐 시각
"""
import argparse
import sys
from collections import Counter


def parse_present(line):
    present = set()
    parts = line.split()
    if not parts or parts[0] != "n":
        sys.exit("check 결과 형식 오류 (\"n …\" 한 줄이어야 함)")
    for p in parts[1:]:
        if "-" in p:
            a, b = (int(x) for x in p.split("-"))
            present.update(range(a, b + 1))
        else:
            present.add(int(p))
    return present


def rel(t, inj):
    return f"{t}" + (f" (+{t - inj} ms)" if inj else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ledger")
    ap.add_argument("check")
    ap.add_argument("--inject", type=int, default=0)
    a = ap.parse_args()

    writes, masters = [], []
    with open(a.ledger, encoding="utf-8") as f:
        for line in f:
            c = line.rstrip("\r\n").split(",")
            if c[0] == "w" and len(c) == 5:
                writes.append((int(c[1]), int(c[2]), c[3], int(c[4])))
            elif c[0] == "m" and len(c) == 3:
                masters.append((int(c[1]), c[2]))
    writes.sort()  # 동시 작업 여러 개가 쓰므로 줄 순서가 시각순과 조금 다를 수 있다
    masters.sort()
    with open(a.check, encoding="utf-8") as f:
        present = parse_present(next((ln for ln in f if ln.startswith("n")), ""))

    ok = [w for w in writes if w[2] == "ok"]
    bad = [w for w in writes if w[2] != "ok"]
    print(f"쓰기 시도 {len(writes)}건, ok {len(ok)}건, 실패 {len(bad)}건")
    for k, v in sorted(Counter(w[2] for w in bad).items()):
        print(f"  실패 {k}: {v}")
    if bad:
        first, last = bad[0][0], bad[-1][0]
        after = next((w[0] for w in ok if w[0] > last), None)
        print(f"실패 구간: 첫 {rel(first, a.inject)} ~ 마지막 {rel(last, a.inject)}"
              + (f", 그 뒤 첫 ok {rel(after, a.inject)}" if after else ", 그 뒤 ok 없음"))
    lost = sorted((w for w in ok if w[1] not in present), key=lambda w: w[0])
    print(f"ok를 받았는데 지금 마스터에 없는 쓰기 (Redis RPO): {len(lost)}건")
    if lost:
        print(f"  시각 폭: {rel(lost[0][0], a.inject)} ~ {rel(lost[-1][0], a.inject)} ({lost[-1][0] - lost[0][0]} ms)")
        print("  n 앞 10개: " + " ".join(str(w[1]) for w in lost[:10]))
    extra = len(present - {w[1] for w in writes})
    if extra:
        print(f"참고: 장부에 없는 n {extra}개가 있다 (같은 ID로 두 번 실행했는지 확인)")
    prev = None
    for t, m in masters:
        if m != prev:
            print(f"Sentinel 마스터: {rel(t, a.inject)} {m}")
            prev = m


if __name__ == "__main__":
    main()
