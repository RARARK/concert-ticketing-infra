#!/usr/bin/env python3
"""D 단계 1개 요약: k6 요약 JSON + sar(web: CPU·NIC, loadgen: CPU) → 한 줄.

사용: python summarize_d.py <결과 디렉터리> <RPS>
한 줄 끝에 STOP이 붙으면 중단 기준(실패율 20% 이상 또는 p95 3초 초과) 도달.
"""
import json
import sys
from pathlib import Path


def metric(m, name, key, default=0.0):
    v = m.get(name, {})
    v = v.get("values", v)  # k6 버전에 따라 values 아래 또는 바로 아래
    return v.get(key, default)


def sar_cpu_avg(path):
    """sar -u 의 Average 줄에서 %idle → 사용률."""
    for line in Path(path).read_text(errors="replace").splitlines():
        p = line.split()
        if p and p[0] == "Average:" and len(p) >= 8 and p[1] == "all":
            idle = float(p[-1])
            steal = float(p[-2])
            return 100.0 - idle, steal
    return None, None


def sar_cpu_max(path):
    best = None
    for line in Path(path).read_text(errors="replace").splitlines():
        p = line.split()
        if len(p) >= 8 and p[1] == "all" and p[0] != "Average:":
            try:
                used = 100.0 - float(p[-1])
            except ValueError:
                continue
            best = used if best is None else max(best, used)
    return best


def sar_tx_avg(path):
    """sar -n DEV 의 Average 줄 중 lo·docker·veth가 아닌 NIC의 txkB/s (가장 큰 값)."""
    best = None
    for line in Path(path).read_text(errors="replace").splitlines():
        p = line.split()
        if p and p[0] == "Average:" and len(p) >= 10 and p[1] not in ("IFACE", "lo", "all") \
                and not p[1].startswith(("docker", "veth", "br-")):
            try:
                tx = float(p[5])
            except ValueError:
                continue
            best = tx if best is None else max(best, tx)
    return best


def main():
    d, r = Path(sys.argv[1]), sys.argv[2]
    data = json.loads((d / f"{r}.k6.json").read_text())
    m = data["metrics"]
    reqs = metric(m, "http_reqs", "count")
    rps = metric(m, "http_reqs", "rate")
    fail = metric(m, "http_req_failed", "rate")
    p50 = metric(m, "http_req_duration", "med")
    p95 = metric(m, "http_req_duration", "p(95)")
    p99 = metric(m, "http_req_duration", "p(99)")
    mx = metric(m, "http_req_duration", "max")
    dropped = metric(m, "dropped_iterations", "count")
    vus = metric(m, "vus_max", "value", metric(m, "vus_max", "max"))
    rx_mb = metric(m, "data_received", "count") / 1e6
    web_cpu, web_steal = sar_cpu_avg(d / f"{r}.web-sar.txt")
    web_cpu_max = sar_cpu_max(d / f"{r}.web-sar.txt")
    lg_cpu, _ = sar_cpu_avg(d / f"{r}.lg-sar.txt")
    tx = sar_tx_avg(d / f"{r}.web-sar.txt")

    def f(x, nd=1):
        return "-" if x is None else f"{x:.{nd}f}"

    stop = " STOP" if fail >= 0.2 or p95 > 3000 else ""
    print(f"rate={r} reqs={int(reqs)} rps={rps:.1f} fail={fail*100:.2f}% "
          f"p50={p50:.1f} p95={p95:.1f} p99={p99:.1f} max={mx:.1f}ms dropped={int(dropped)} vus_max={int(vus)} "
          f"web_cpu={f(web_cpu)}%(max {f(web_cpu_max)}, steal {f(web_steal)}) lg_cpu={f(lg_cpu)}% "
          f"web_tx={f(tx, 0)}kB/s k6_rx={rx_mb:.1f}MB{stop}")


if __name__ == "__main__":
    main()
