#!/usr/bin/env python3
"""S2 k6 원시 출력 → 단계별·API별·phase별 지연·요청 수·오류 (4단계, 표준 라이브러리만).

k6 요약(SUMMARY_OUT)은 실행 전체를 합친 값이라 단계별 값이 없다. 원시 출력(CSV)을 setup이 기록한
단계 경계 시각(setup_data.stages)으로 잘라 계산한다. 사용자가 느끼는 시간(LB 구간 포함)의 기준은 k6 값이다.

  # 1) loadgen: 원시 출력과 함께 실행 (타임스탬프는 ms로)
  K6_CSV_TIME_FORMAT=unix_milli k6 run --out csv=results/L2.raw.csv.gz -e SUMMARY_OUT=results/L2.json ... s2-step.js
  # 2) loadgen: 필요한 열만 남겨 줄임 (원시의 약 1/10 이하) → PC로 가져옴
  python3 s2_stages.py slim results/L2.raw.csv.gz results/L2.slim.csv.gz
  # 3) 단계별 표 (원시·slim 둘 다 입력 가능)
  python3 s2_stages.py report results/L2.json results/L2.slim.csv.gz [--json results/L2.stages.json]

slim 열: ts_ms,name,phase,status,dur_ms  (http_req_duration 표본만, setup 요청 제외)
→ URL·사용자 ID·응답 본문은 원래 원시 출력에도 없고(name 태그가 URL 대신 들어감) slim에도 없다.

계산
- 백분위: k6와 같은 선형 보간 (정렬 후 (n-1)·p 위치)
- 오류: 5xx + 응답 없음(status 0: 타임아웃·연결 오류) = k6 http_req_failed와 같은 기준. 409·402·404·304는 정상 응답
- 표본의 시각은 k6가 기록한 시각(요청 완료 무렵)이다. 단계 경계 근처 표본은 요청 시간만큼 옆 단계로 들어갈 수 있다
- 마지막 단계 뒤(gracefulRampDown 동안 끝나는 요청)는 "tail"로 따로 둔다
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

SLIM_HEADER = ["ts_ms", "name", "phase", "status", "dur_ms"]
KST = timezone(timedelta(hours=9))
# SLO (기획서 1절): API별 p95·p99 한도(ms)와 에러율 한도
# 대기 상태 확인(queue_status) p95 < 300ms는 5단계 지시서 4절 ① (좌석 조회 p95와 따로 판정, 5xx는 ALL 오류율에 포함)
SLO = {"seats": {"p95": 300}, "holds": {"p95": 500, "p99": 1000}, "queue_status": {"p95": 300}}
ERROR_RATE_SLO = 0.001
API_ORDER = ["ALL", "concerts", "queue_enter", "queue_status", "layout", "seats", "holds", "payments", "bookings"]


def open_text(path: str, mode: str):
    if path.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path, mode.replace("t", "") + "b"), encoding="utf-8", newline="")
    return open(path, mode, encoding="utf-8", newline="")


def phase_of(extra_tags: str) -> str:
    # extra_tags 예: "phase=open" 또는 "a=1&phase=soldout"
    for part in extra_tags.split("&"):
        if part.startswith("phase="):
            return part[6:]
    return ""


def raw_samples(f, header: list[str]):
    """k6 CSV에서 http_req_duration 표본만 (ts_ms, name, phase, status, dur_ms)."""
    idx = {h: i for i, h in enumerate(header)}
    need = ["metric_name", "timestamp", "metric_value", "group", "name", "status", "extra_tags"]
    missing = [n for n in need if n not in idx]
    if missing:
        sys.exit(f"k6 CSV 열이 없다: {missing}")
    lines = (line for line in f if line.startswith("http_req_duration,"))
    warned = False
    for row in csv.reader(lines):
        if row[idx["group"]] == "::setup":
            continue  # setup의 /api/version 확인 요청
        ts = float(row[idx["timestamp"]])
        if ts < 1e11:  # 초 단위 (K6_CSV_TIME_FORMAT 미설정)
            if not warned:
                print("경고: 타임스탬프가 초 단위다 → 단계 경계 ±1초. K6_CSV_TIME_FORMAT=unix_milli 권장", file=sys.stderr)
                warned = True
            ts *= 1000
        status = row[idx["status"]] or "0"
        yield int(ts), row[idx["name"]], phase_of(row[idx["extra_tags"]]), int(status), float(row[idx["metric_value"]])


def samples(path: str):
    f = open_text(path, "rt")
    first = f.readline().rstrip("\r\n")
    header = next(csv.reader([first]))
    if header == SLIM_HEADER:
        for row in csv.reader(f):
            yield int(row[0]), row[1], row[2], int(row[3]), float(row[4])
    elif header and header[0] == "metric_name":
        yield from raw_samples(f, header)
    else:
        sys.exit(f"알 수 없는 입력 형식 (첫 줄: {first[:80]})")
    f.close()


def cmd_slim(args) -> None:
    n = 0
    with open_text(args.out, "wt") as out:
        w = csv.writer(out, lineterminator="\n")
        w.writerow(SLIM_HEADER)
        for ts, name, phase, status, dur in samples(args.raw):
            w.writerow([ts, name, phase, status, f"{dur:.3f}"])
            n += 1
    print(f"slim: 표본 {n}건 → {args.out}")


def percentile(sorted_vals: list[float], p: float) -> float:
    # k6와 같은 선형 보간
    if not sorted_vals:
        return math.nan
    k = (len(sorted_vals) - 1) * p
    lo = math.floor(k)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def parse_utc(s: str) -> int:
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)


def kst(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, KST).strftime("%H:%M:%S")


def load_stages(summary_path: str) -> tuple[str, list[dict]]:
    try:
        with open(summary_path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        sys.exit(f"요약 JSON을 읽지 못했다 ({type(e).__name__}): 첫 인자는 SUMMARY_OUT JSON, 둘째가 CSV")
    setup = data.get("setup_data") or {}
    stages = setup.get("stages")
    if not stages:
        sys.exit("요약 JSON에 setup_data.stages가 없다 (SUMMARY_OUT으로 저장한 파일인지 확인)")
    out = []
    for s in stages:
        out.append({"label": s["label"], "target": s["target"], "start": parse_utc(s["start_utc"]), "end": parse_utc(s["end_utc"])})
    return setup.get("test_id", "?"), out


def stat(vals: list[float], statuses: list[int], seconds: float) -> dict:
    vals.sort()
    n = len(vals)
    err5 = sum(1 for s in statuses if s >= 500)
    none = sum(1 for s in statuses if s == 0)
    return {
        "count": n,
        "rps": n / seconds if seconds > 0 else math.nan,
        "p50": percentile(vals, 0.50),
        "p95": percentile(vals, 0.95),
        "p99": percentile(vals, 0.99),
        "max": vals[-1] if vals else math.nan,
        "err_5xx": err5,
        "err_none": none,
        "err_rate": (err5 + none) / n if n else math.nan,
    }


def slo_mark(api: str, st: dict) -> str:
    marks = []
    for key, limit in SLO.get(api, {}).items():
        marks.append(f"{key}{'✓' if st[key] < limit else '✗'}")
    if api == "ALL":
        marks.append(f"err{'✓' if st['err_rate'] < ERROR_RATE_SLO else '✗'}")
    return " ".join(marks)


def cmd_report(args) -> None:
    test_id, stages = load_stages(args.summary)
    last_end = stages[-1]["end"]
    # 버킷: (단계 번호, api, phase) → [지연], [상태]
    durs: dict = defaultdict(list)
    stats_: dict = defaultdict(list)
    tail_first = tail_last = None
    before = 0
    for ts, name, phase, status, dur in samples(args.data):
        if ts < stages[0]["start"]:
            before += 1
            continue
        si = None
        for i, s in enumerate(stages):
            if ts < s["end"]:
                si = i
                break
        if si is None:
            si = len(stages)  # tail
            tail_first = ts if tail_first is None else min(tail_first, ts)
            tail_last = ts if tail_last is None else max(tail_last, ts)
        durs[(si, name, phase)].append(dur)
        stats_[(si, name, phase)].append(status)

    rows = []
    n_stage = len(stages) + (1 if tail_first is not None else 0)
    for si in range(n_stage):
        if si < len(stages):
            s = stages[si]
            label, target, start, end = s["label"], s["target"], s["start"], s["end"]
        else:
            label, target, start, end = "tail(정리)", 0, last_end, max(tail_last + 1, last_end + 1)
        seconds = (end - start) / 1000
        keys = [k for k in durs if k[0] == si]
        phases = sorted({k[2] for k in keys})
        apis = [a for a in API_ORDER if a == "ALL" or any(k[1] == a for k in keys)]
        apis += sorted({k[1] for k in keys} - set(API_ORDER))
        for api in apis:
            for ph in ["all"] + (phases if len(phases) > 1 else []):
                sel = [k for k in keys if (api == "ALL" or k[1] == api) and (ph == "all" or k[2] == ph)]
                if not sel:
                    continue
                vals = [v for k in sel for v in durs[k]]
                sts = [v for k in sel for v in stats_[k]]
                st = stat(vals, sts, seconds)
                rows.append({"stage": si, "label": label, "target": target, "start_kst": kst(start), "end_kst": kst(end),
                             "seconds": seconds, "api": api, "phase": ph, **st, "slo": slo_mark(api, st) if ph == "all" else ""})

    # 전체 (k6 요약 s2_api_*·http_req_failed와 대조용, tail 포함)
    all_start = stages[0]["start"]
    all_end = max(tail_last + 1, last_end) if tail_last is not None else last_end
    for api in API_ORDER + sorted({k[1] for k in durs} - set(API_ORDER)):
        sel = [k for k in durs if api == "ALL" or k[1] == api]
        if not sel:
            continue
        st = stat([v for k in sel for v in durs[k]], [v for k in sel for v in stats_[k]], (all_end - all_start) / 1000)
        rows.append({"stage": "전체", "label": "", "target": "", "start_kst": kst(all_start), "end_kst": kst(all_end),
                     "seconds": (all_end - all_start) / 1000, "api": api, "phase": "all", **st, "slo": slo_mark(api, st)})

    print(f"# {test_id} 단계별 결과 (k6 원시 출력, 지연 ms)")
    if before:
        print(f"(첫 단계 시작 전 표본 {before}건 제외)")
    print()
    print("| 단계 | 구간 KST | VU | API | phase | 요청 | RPS | p50 | p95 | p99 | max | 5xx | 응답 없음 | 오류율 | SLO |")
    print("|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    f1 = lambda v: "-" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.1f}"  # noqa: E731
    for r in rows:
        print(f"| {r['stage']} {r['label']} | {r['start_kst']}~{r['end_kst']} | {r['target']} | {r['api']} | {r['phase']} | "
              f"{r['count']} | {f1(r['rps'])} | {f1(r['p50'])} | {f1(r['p95'])} | {f1(r['p99'])} | {f1(r['max'])} | "
              f"{r['err_5xx']} | {r['err_none']} | {r['err_rate'] * 100:.3f}% | {r['slo']} |")
    print()
    print("- SLO: seats p95 < 300ms, holds p95 < 500ms·p99 < 1s, 오류율(5xx·응답 없음) < 0.1% (기획서 1절), "
          "queue_status p95 < 300ms (5단계 지시서 4절). ✓ 충족 / ✗ 미달")
    print("- ramp 단계는 VU가 변하는 중이라 판정은 hold 단계 기준. phase=soldout은 매진 뒤 요청")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"test_id": test_id, "rows": rows}, f, ensure_ascii=False, indent=1)
        print(f"- JSON: {args.json}")


def main() -> None:
    # Windows 콘솔(cp949)에서도 한글·✓가 깨지지 않게 (리다이렉트한 파일도 UTF-8)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap =argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("slim", help="k6 원시 CSV → 필요한 열만 (gzip 권장)")
    s.add_argument("raw")
    s.add_argument("out")
    s.set_defaults(fn=cmd_slim)
    r = sub.add_parser("report", help="단계별·API별·phase별 표")
    r.add_argument("summary", help="SUMMARY_OUT JSON (setup_data.stages)")
    r.add_argument("data", help="원시 CSV 또는 slim CSV (.gz 가능)")
    r.add_argument("--json", help="결과 JSON 경로")
    r.set_defaults(fn=cmd_report)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
