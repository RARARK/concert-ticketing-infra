#!/usr/bin/env python3
"""대기열 공정성·대기 시간 집계 (5단계 지시서 4절 ②~④, 6-2). Python 표준 라이브러리만.

k6 로그에서 QREC 줄만 읽는다 (같은 로그의 FLAGS·STAGE·호스트 이름 줄은 무시).
QREC 줄 = 사용자 1명의 대기열 결과 (lib/s2-flow.js qrec). 사용자 ID·응답 본문은 들어 있지 않다:

  QREC test=L3 t0_ms=... join_seq=17 admitted_at_ms=... wait_ms=5012 outcome=admitted end_ms=...
  outcome: admitted(입장) / soldout(입장 못 하고 매진) / timeout(QUEUE_MAX_WAIT_S 초과)

계산:
- ③ 공정성 위반 쌍 수: join_seq가 작은데(먼저 줄 섬) admitted_at_ms가 더 큰(늦게 입장) 쌍. 같은 시각(같은 Lua 호출로
  함께 입장)은 위반이 아니다. 서버 시각(Redis TIME)만 비교한다. Lua FIFO라 0이어야 하며, 0이 아니면 버그
- ② 대기 시간 p50·p95·최대: 사용자 측(줄 서기 요청 → admitted 응답, 상태 확인 간격만큼 거침)
- ④ 매진까지 시간(첫 soldout 관찰, 시작 후 초), 매진 전 입장 수, 입장 못 하고 매진을 본 수
- 전제: admitted_at_ms = 입장 만료 시각 − QUEUE_SESSION_SECONDS → 측정 중 세션 길이를 바꾸지 않는다

사용:
  python3 s2_queue.py results/L3.log [--json results/L3.queue.json] > results/L3.queue.md
  (k6 출력을 tee로 저장한 파일, 또는 --log-output=file=... 파일. .gz도 됨)
"""

from __future__ import annotations

import argparse
import gzip
import json
import math
import re
import sys

FIELD = re.compile(r"(\w+)=([^\s\"]+)")


def open_text(path: str):
    return gzip.open(path, "rt", encoding="utf-8", errors="replace") if path.endswith(".gz") else open(
        path, encoding="utf-8", errors="replace"
    )


def as_int(v: str | None) -> int | None:
    if v is None or v == "-":
        return None
    try:
        return int(float(v))
    except ValueError:
        return None


def read_records(path: str) -> list[dict]:
    recs = []
    with open_text(path) as f:
        for line in f:
            i = line.find("QREC ")
            if i < 0:
                continue
            fields = dict(FIELD.findall(line[i + 5 :]))
            if "outcome" not in fields:
                continue
            recs.append(
                {
                    "test": fields.get("test", ""),
                    "t0_ms": as_int(fields.get("t0_ms")),
                    "seq": as_int(fields.get("join_seq")),
                    "adm": as_int(fields.get("admitted_at_ms")),
                    "wait_ms": as_int(fields.get("wait_ms")),
                    "outcome": fields["outcome"],
                    "end_ms": as_int(fields.get("end_ms")),
                }
            )
    return recs


def count_inversions(pairs: list[tuple[int, int]]) -> int:
    """(join_seq, admitted_at_ms)를 join_seq 순으로 놓고 admitted_at_ms가 엄격히 줄어드는 쌍 수. 병합 정렬 O(n log n)."""
    seq_sorted = [adm for _, adm in sorted(pairs)]

    def sort_count(a: list[int]) -> tuple[list[int], int]:
        if len(a) <= 1:
            return a, 0
        mid = len(a) // 2
        left, x = sort_count(a[:mid])
        right, y = sort_count(a[mid:])
        merged, inv, i, j = [], x + y, 0, 0
        while i < len(left) and j < len(right):
            if left[i] <= right[j]:  # 같은 시각은 위반 아님
                merged.append(left[i])
                i += 1
            else:
                merged.append(right[j])
                inv += len(left) - i
                j += 1
        merged += left[i:] + right[j:]
        return merged, inv

    return sort_count(seq_sorted)[1]


def percentile(sorted_vals: list[float], q: float) -> float:
    """k6와 같은 선형 보간."""
    if not sorted_vals:
        return math.nan
    pos = (len(sorted_vals) - 1) * q
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def analyze(recs: list[dict]) -> dict:
    admitted = [r for r in recs if r["outcome"] == "admitted"]
    soldout = [r for r in recs if r["outcome"] == "soldout"]
    timeout = [r for r in recs if r["outcome"] == "timeout"]
    pairs = [(r["seq"], r["adm"]) for r in admitted if r["seq"] is not None and r["adm"] is not None]
    seqs = [p[0] for p in pairs]
    waits = sorted(r["wait_ms"] / 1000 for r in admitted if r["wait_ms"] is not None)
    t0 = min((r["t0_ms"] for r in recs if r["t0_ms"]), default=None)
    first_soldout = min((r["end_ms"] for r in soldout if r["end_ms"]), default=None)
    out = {
        "test": sorted({r["test"] for r in recs}),
        "records": len(recs),
        "admitted": len(admitted),
        "soldout_without_admission": len(soldout),
        "timeout": len(timeout),
        "fairness_pairs_checked": len(pairs),
        "fairness_violation_pairs": count_inversions(pairs),
        "duplicate_join_seq": len(seqs) - len(set(seqs)),
        "admitted_without_seq": len(admitted) - len(pairs),
        "wait_s": {
            "p50": percentile(waits, 0.50),
            "p95": percentile(waits, 0.95),
            "max": waits[-1] if waits else math.nan,
            "count": len(waits),
        },
        "soldout_first_seen_s": (first_soldout - t0) / 1000 if first_soldout and t0 else None,
        "admitted_before_soldout": (
            sum(1 for r in admitted if r["adm"] is not None and r["adm"] < first_soldout) if first_soldout else len(admitted)
        ),
    }
    return out


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except AttributeError:
            pass
    ap = argparse.ArgumentParser(description="k6 로그의 QREC 줄 → 대기열 공정성·대기 시간")
    ap.add_argument("log", help="k6 로그 (tee로 저장한 출력, .gz 가능)")
    ap.add_argument("--json", help="결과 JSON 경로")
    args = ap.parse_args()
    try:
        recs = read_records(args.log)
    except OSError as e:
        sys.exit(f"로그를 읽을 수 없다: {args.log} ({type(e).__name__})")
    if not recs:
        sys.exit("QREC 줄이 없다: 대기열이 켜진 실행(QUEUE=1)의 k6 로그인지 확인")
    a = analyze(recs)
    f1 = lambda v: "-" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.1f}"  # noqa: E731
    print(f"# {', '.join(a['test'])} 대기열 결과 (k6 QREC {a['records']}줄)")
    print()
    print("| 항목 | 값 |")
    print("|---|---:|")
    print(f"| 입장 | {a['admitted']} |")
    print(f"| 입장 못 하고 매진을 봄 | {a['soldout_without_admission']} |")
    print(f"| 대기 포기(QUEUE_MAX_WAIT_S 초과) | {a['timeout']} |")
    print(f"| **공정성 위반 쌍** (먼저 줄 섰는데 늦게 입장) | **{a['fairness_violation_pairs']}** (검사 {a['fairness_pairs_checked']}명) |")
    print(f"| 순번 중복 | {a['duplicate_join_seq']} |")
    print(f"| 대기 시간 p50 / p95 / 최대 (초, 사용자 측) | {f1(a['wait_s']['p50'])} / {f1(a['wait_s']['p95'])} / {f1(a['wait_s']['max'])} |")
    print(f"| 매진 처음 관찰 (시작 후 초) | {f1(a['soldout_first_seen_s'])} |")
    print(f"| 매진 전 입장 | {a['admitted_before_soldout']} |")
    print()
    print("- 공정성: 서버 시각(join_seq, admitted_at_ms)만 비교. 같은 시각 입장(같은 Lua 호출)은 위반 아님. 0이어야 함")
    print("- 대기 시간은 사용자 측 값이라 상태 확인 간격(5초)만큼 거칠다. 서버 값은 ticketing_queue_wait_seconds")
    print("- 전제: 측정 중 QUEUE_SESSION_SECONDS를 바꾸지 않는다 (admitted_at_ms = 만료 시각 − 세션 길이)")
    print("- 시험이 끝날 때 대기 중이던 사용자(VU 중단)는 QREC가 없어 집계에서 빠진다")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            clean = json.loads(json.dumps(a), parse_constant=lambda _: None)  # NaN → null
            json.dump(clean, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
