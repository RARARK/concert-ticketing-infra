#!/usr/bin/env python3
"""S1 장애 probe CSV 분석 (표준 라이브러리만 사용).

사용:
  python analyze.py <probe.csv> --inject <ms> --recover <ms> [--target web-1] [--n 20] [--max-obs 180] [--slo 30]

판정 (요청은 발사 시각 순):
  감지·제외 시간 = 주입 시각 ~ "이후 연속 N회 모두 성공이고 모두 target이 아닌 노드"가 시작되는 첫 요청의 발사 시각.
                  관찰 상한(--max-obs, 복구 시각 이전) 안에 없으면 "자동 제외 안 됨".
  복구 시간     = 복구 시각 ~ "연속 N회 모두 성공이고 target 비율 40~60%"가 시작되는 첫 요청의 발사 시각.
  주의: 클라이언트 측정만으로는 'LB가 target을 제외함'과 'LB가 실패 요청을 다른 노드로 재시도함'을 구분할 수 없다.
        실패 없이 지연만 늘면 재시도일 가능성이 크다.
"""
import argparse
import csv
import statistics
import sys


def load(path):
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append({
                "seq": int(r["seq"]),
                "sent": int(r["sent_ms"]),
                "done": int(r["done_ms"]),
                "code": r["http_code"],
                "rc": int(r["curl_exit"]),
                "node": r["node"],
                "lat": float(r["latency_ms"]) if r["latency_ms"] else None,
            })
    rows.sort(key=lambda r: r["sent"])
    return rows


def ok(r):
    return r["code"] == "200" and r["rc"] == 0 and r["node"] != ""


def is_target(r, target):
    return target in r["node"]


def pct(values, p):
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, max(0, int(round(p / 100 * len(v))) - 1))]


def summarize(name, rows, target):
    if not rows:
        print(f"  [{name}] 요청 없음")
        return
    fails = [r for r in rows if not ok(r)]
    lat = [r["lat"] for r in rows if ok(r) and r["lat"] is not None]
    tgt = sum(1 for r in rows if ok(r) and is_target(r, target))
    other = sum(1 for r in rows if ok(r) and not is_target(r, target))
    span = (rows[-1]["sent"] - rows[0]["sent"]) / 1000
    rc_kinds = {}
    for r in fails:
        rc_kinds[f"curl{r['rc']}/http{r['code']}"] = rc_kinds.get(f"curl{r['rc']}/http{r['code']}", 0) + 1
    print(f"  [{name}] 요청 {len(rows)}회 ({span:.1f}s), 실패 {len(fails)} ({len(fails) / len(rows) * 100:.1f}%) {rc_kinds or ''}")
    print(f"           성공 응답: {target} {tgt} / 기타 {other}")
    if lat:
        print(f"           성공 지연 ms: p50 {pct(lat, 50):.1f}, p95 {pct(lat, 95):.1f}, max {max(lat):.1f}")


def find_streak(rows, start_idx, stop_ms, n, cond_window):
    """start_idx부터 발사 시각이 stop_ms 미만인 요청 중, 길이 n 창이 cond_window를 만족하는 첫 시작 인덱스."""
    i = start_idx
    while i + n <= len(rows) and rows[i]["sent"] < stop_ms:
        if cond_window(rows[i:i + n]):
            return i
        i += 1
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--inject", type=int, required=True, help="장애 주입 시각 (epoch ms, fault.sh 시작 시각)")
    ap.add_argument("--recover", type=int, required=True, help="복구 시각 (epoch ms, fault.sh 시작 시각)")
    ap.add_argument("--target", default="web-1", help="장애를 주입한 노드 이름 일부")
    ap.add_argument("--n", type=int, default=20, help="안정 판정 연속 요청 수")
    ap.add_argument("--max-obs", type=int, default=180, help="감지 관찰 상한 (초)")
    ap.add_argument("--slo", type=float, default=30.0, help="페일오버 SLO (초)")
    a = ap.parse_args()

    rows = load(a.csv)
    if not rows:
        sys.exit("CSV에 요청이 없음")
    t = a.target
    base = [r for r in rows if r["sent"] < a.inject]
    fault = [r for r in rows if a.inject <= r["sent"] < a.recover]
    recov = [r for r in rows if r["sent"] >= a.recover]

    print(f"파일: {a.csv}")
    print(f"주입 {a.inject} / 복구 {a.recover} (장애 구간 {(a.recover - a.inject) / 1000:.1f}s), target={t}, N={a.n}")
    print("\n구간별 요약")
    summarize("기준", base, t)
    summarize("장애", fault, t)
    summarize("복구 후", recov, t)

    # probe 시간 범위가 장애·복구 구간을 덮지 못하면 측정으로 쓸 수 없다
    if not base or not fault or not recov:
        print("\n측정 무효: 기준·장애·복구 후 구간 중 요청이 없는 구간이 있다 (probe 시간 범위와 주입·복구 시각을 확인)")
        sys.exit(3)

    # 감지·제외
    print("\n감지·제외")
    i0 = next((i for i, r in enumerate(rows) if r["sent"] >= a.inject), None)
    stop = min(a.recover, a.inject + a.max_obs * 1000)
    det = None
    if i0 is not None:
        det = find_streak(rows, i0, stop, a.n,
                          lambda w: all(ok(r) and not is_target(r, t) for r in w))
    fails_in_fault = [r for r in fault if not ok(r)]
    if fails_in_fault:
        print(f"  주입 후 첫 실패: +{(fails_in_fault[0]['sent'] - a.inject) / 1000:.1f}s, "
              f"마지막 실패: +{(fails_in_fault[-1]['sent'] - a.inject) / 1000:.1f}s, 실패 {len(fails_in_fault)}회")
    else:
        print("  장애 구간 실패 0회 (LB 재시도 또는 즉시 제외 가능성 → 지연 변화 확인)")
    if det is None:
        print(f"  결과: 자동 제외 안 됨 (관찰 {(stop - a.inject) / 1000:.0f}s 동안 연속 {a.n}회 '{t} 제외' 상태 없음)")
    else:
        sec = (rows[det]["sent"] - a.inject) / 1000
        verdict = "SLO 충족" if sec <= a.slo else "SLO 초과"
        print(f"  결과: 감지·제외 시간 {sec:.1f}s (요청 seq {rows[det]['seq']}부터 연속 {a.n}회 다른 노드만 응답) → {a.slo:.0f}s {verdict}")

    # 복구
    print("\n복구 (다시 분산에 포함)")
    j0 = next((i for i, r in enumerate(rows) if r["sent"] >= a.recover), None)
    if j0 is None:
        print("  복구 후 요청 없음")
        return
    k = next((i for i in range(j0, len(rows)) if ok(rows[i]) and is_target(rows[i], t)), None)
    if k is None:
        print(f"  {t} 재등장 없음")
        print(f"  결과: 관찰 구간 안에 복구되지 않음")
        return
    print(f"  {t} 첫 재등장: +{(rows[k]['sent'] - a.recover) / 1000:.1f}s (seq {rows[k]['seq']})")
    lo, hi = round(a.n * 0.4), round(a.n * 0.6)
    # 창은 target 첫 재등장 이후에서만 시작한다 (재등장 전 구간이 창에 섞여 판정이 앞당겨지는 것을 막음)
    rec = find_streak(rows, k, rows[-1]["sent"] + 1, a.n,
                      lambda w: all(ok(r) for r in w) and lo <= sum(is_target(r, t) for r in w) <= hi)
    if rec is None:
        print(f"  결과: 관찰 구간 안에 안정 분산(연속 {a.n}회 성공, {t} {lo}~{hi}회) 없음")
    else:
        print(f"  결과: 복구 시간 {(rows[rec]['sent'] - a.recover) / 1000:.1f}s (seq {rows[rec]['seq']}부터 안정 분산)")


if __name__ == "__main__":
    main()
