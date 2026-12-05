"""sentinel-events.sh가 모은 Sentinel 로그 줄을 epoch ms로 바꿔 시각순 표와 요약을 낸다 (표준 라이브러리만).

입력 파일 한 줄: "<vm>|<로그 줄>" 또는 "<vm>|TZ +0900" 또는 "VM <vm> 없음/접속 실패"
Redis 로그 줄 형식: "<pid>:X 05 Dec 2026 01:36:11.319 # +switch-master mymaster 192.168.0.21 6379 192.168.0.22 6379"
사용: python sentinel_events.py <입력> <since ms|0> <until ms|0> <inject ms|0> [csv 경로|""]
"""
import csv
import re
import sys
from datetime import datetime, timedelta, timezone

LINE = re.compile(r"^\d+:X (\d{2} \w{3} \d{4} \d{2}:\d{2}:\d{2}\.\d{3}) [#*.-] ([+-][a-z][a-z0-9-]*)\s*(.*)$")
MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
KST = timezone(timedelta(hours=9))


def parse_tz(s):
    m = re.fullmatch(r"([+-])(\d{2})(\d{2})", s.strip())
    if not m:
        return None
    sign = 1 if m.group(1) == "+" else -1
    return timezone(sign * timedelta(hours=int(m.group(2)), minutes=int(m.group(3))))


def to_ms(stamp, tz):
    # 로케일에 기대지 않고 월 이름을 직접 바꾼다
    d, mon, y, hms = stamp.split(" ")
    h, mi, rest = hms.split(":")
    sec, ms = rest.split(".")
    dt = datetime(int(y), MONTHS[mon], int(d), int(h), int(mi), int(sec), int(ms) * 1000, tzinfo=tz)
    return int(dt.timestamp() * 1000)


def main():
    path, since, until, inject = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    out_csv = sys.argv[5] if len(sys.argv) > 5 else ""
    tzs, events, notes = {}, [], []
    for raw in open(path, encoding="utf-8", errors="replace"):
        raw = raw.rstrip("\n")
        if raw.startswith("VM "):
            notes.append(raw)
            continue
        vm, _, line = raw.partition("|")
        if line.startswith("TZ "):
            tzs[vm] = parse_tz(line[3:])
            continue
        m = LINE.match(line)
        if not m:
            continue
        tz = tzs.get(vm)
        if tz is None:
            notes.append(f"{vm}: 시간대를 받지 못해 건너뜀")
            continue
        ts = to_ms(m.group(1), tz)
        if (since and ts < since) or (until and ts > until):
            continue
        events.append((ts, vm, m.group(2), m.group(3)))
    events.sort()
    for n in notes:
        print(f"참고: {n}")
    if not events:
        print("이벤트 없음 (구간·Sentinel 로그 확인)")
        return
    print("epoch_ms        KST                      " + ("+주입ms  " if inject else "") + "vm        이벤트")
    for ts, vm, ev, args in events:
        kst = datetime.fromtimestamp(ts / 1000, KST).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        rel = f"{ts - inject:>+8} " if inject else ""
        print(f"{ts}  {kst}  {rel}{vm:<9} {ev} {args}")
    if out_csv:
        with open(out_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["epoch_ms", "vm", "event", "args"] + (["since_inject_ms"] if inject else []))
            for ts, vm, ev, args in events:
                w.writerow([ts, vm, ev, args] + ([ts - inject] if inject else []))
        print(f"저장: {out_csv}")
    if inject:
        # 요약: 주입 이후 처음 나온 판정·전환 (어느 Sentinel이든 가장 이른 것)
        print("요약 (주입 후 가장 이른 이벤트, ms):")
        for ev in ("+sdown", "+odown", "+try-failover", "+elected-leader", "+promoted-slave", "+switch-master",
                   "+convert-to-slave", "+failover-end", "+tilt"):
            hit = next(((ts, vm, a) for ts, vm, e, a in events if e == ev and ts >= inject), None)
            if hit:
                print(f"  {ev:<18} +{hit[0] - inject} ms ({hit[1]}) {hit[2]}")
            else:
                print(f"  {ev:<18} 없음")


if __name__ == "__main__":
    main()
