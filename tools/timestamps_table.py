"""collect-timestamps.sh 원본을 VM별 구간표로 바꾼다.

입력 줄: "<vm> <단계> <epoch초.밀리초> <ISO>" 또는 "<vm> #status <cloud-init 상태>"
출력: VM별 cloudinit_start 기준 각 단계 경과초, 구간 소요(이전 단계부터), 실패·건너뜀 표시
"""
import argparse
from collections import defaultdict

ORDER = ["cloudinit_start", "runcmd_start", "ufw_done", "egress_ready", "apt_update_done",
         "apt_download_done", "apt_install_done", "image_pull_done", "container_started",
         "healthz_ok", "frontend_ok", "haproxy_ok", "redis_ok", "postgres_ok", "prometheus_ok",
         "grafana_ok", "k6_installed", "provision_done"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("raw")
    ap.add_argument("--t0", type=int, help="기준 epoch ms (예: apply 시작)")
    a = ap.parse_args()
    steps, status, bad = defaultdict(dict), {}, defaultdict(list)
    for line in open(a.raw, encoding="utf-8"):
        parts = line.split()
        if len(parts) < 3:
            continue
        vm, key = parts[0], parts[1]
        if key == "#status":
            status[vm] = " ".join(parts[2:])
            continue
        try:
            t = float(parts[2])
        except ValueError:
            continue
        if key.endswith(("_failed", "_skipped", "_timeout")):
            bad[vm].append(key)
        # 재부팅하면 cloudinit_start가 다시 찍힌다: 첫 값을 쓴다
        steps[vm].setdefault(key, t)
    vms = sorted(steps, key=lambda v: (v.split("-")[0], v))
    for vm in vms:
        s = steps[vm]
        base = s.get("cloudinit_start")
        print(f"== {vm}  [{status.get(vm, '?')}]" + (f"  실패: {' '.join(bad[vm])}" if bad[vm] else ""))
        prev = base
        for k in ORDER:
            if k not in s:
                continue
            t = s[k]
            rel = t - base if base else float("nan")
            seg = t - prev if prev else float("nan")
            extra = f"  (기준부터 {t - a.t0 / 1000:7.1f}s)" if a.t0 else ""
            print(f"  {k:18s} +{rel:7.1f}s  구간 {seg:6.1f}s{extra}")
            prev = t
    # 역할별 요약: apt 다운로드(갱신 포함)·설치, 이미지 pull
    print("\n요약 (초): vm, egress 대기, apt 목록+다운로드, apt 설치, 이미지 pull, 시작→완료")
    for vm in vms:
        s = steps[vm]
        def d(a_, b_):
            return f"{s[b_] - s[a_]:6.1f}" if a_ in s and b_ in s else "     -"
        print(f"  {vm:11s} {d('runcmd_start', 'egress_ready')} {d('egress_ready', 'apt_download_done')} "
              f"{d('apt_download_done', 'apt_install_done')} {d('apt_install_done', 'image_pull_done')} "
              f"{d('cloudinit_start', 'provision_done')}")


if __name__ == "__main__":
    main()
