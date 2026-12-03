#!/usr/bin/env python3
"""CloudStack VM 정지·시작·상태 (S1 c-vmstop 장애 주입용).

사용:
  cs_vm_power.py <tfvars> status (--name <VM 이름> | --network-id <id> --ip <사설 IP>)
  cs_vm_power.py <tfvars> stop   (대상 지정 같음) [--yes]   stopVirtualMachine (forced=false, 정상 종료)
  cs_vm_power.py <tfvars> start  (대상 지정 같음) [--yes]   startVirtualMachine

- 2단계(2026-12-04): VM 이름에 학번이 들어가므로 도구는 terraform output의 network_id + 사설 IP로 대상을 찾는다.

- stop/start는 --yes가 없으면 보낼 요청만 출력하고 실행하지 않는다 (dry-run).
- 대상은 정확히 1개 일치할 때만. 이름이 'spike-'(1단계)·'ct-'(2단계)로 시작하지 않는 VM은 거부한다.
- 마지막 줄은 fault.sh와 같은 형식: "<동작> <요청 시작 ms> <작업 완료 ms> <종료코드>" (이 PC 시계)
- 키·시크릿은 서명에만 쓰고 모든 출력은 redact()를 거친다.
"""
import argparse
import json
import sys
import time

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from cs_lb_healthcheck import CS  # noqa: E402  (서명·가림·비동기 대기 재사용)


def now_ms():
    return int(time.time() * 1000)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tfvars")
    ap.add_argument("action", choices=["status", "stop", "start"])
    ap.add_argument("--name")
    ap.add_argument("--network-id")
    ap.add_argument("--ip")
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args()
    if bool(a.name) == bool(a.network_id and a.ip):
        ap.error("--name 또는 (--network-id와 --ip) 중 하나로 대상을 지정한다")
    cs = CS(a.tfvars)

    if a.name:
        r = cs.call("listVirtualMachines", name=a.name, listall="true")
        vms = [v for v in (r.get("virtualmachine") or []) if v.get("name") == a.name] if isinstance(r, dict) else []
        what = f"이름 '{a.name}'"
    else:
        r = cs.call("listVirtualMachines", networkid=a.network_id, listall="true")
        found = (r.get("virtualmachine") or []) if isinstance(r, dict) else []
        vms = [v for v in found
               if any(n.get("ipaddress") == a.ip and n.get("networkid") == a.network_id for n in v.get("nic") or [])]
        what = f"사설 IP {a.ip}"
    if len(vms) != 1:
        sys.exit(cs.redact(f"VM({what})을 정확히 1개 찾지 못함 (찾은 수: {len(vms)}) {r if '_error' in r else ''}"))
    vm = vms[0]
    if not vm.get("name", "").startswith(("spike-", "ct-")):
        sys.exit("spike-·ct- 로 시작하는 VM만 다룬다")
    print(f"VM {vm['name']} state={vm.get('state')}", file=sys.stderr)
    if a.action == "status":
        print(vm.get("state"))
        return

    cmd = "stopVirtualMachine" if a.action == "stop" else "startVirtualMachine"
    params = {"id": vm["id"]}
    if a.action == "stop":
        params["forced"] = "false"
    print(f"요청: {cmd} name={vm['name']} {json.dumps({k: v for k, v in params.items() if k != 'id'})}", file=sys.stderr)
    if not a.yes:
        print("dry-run: --yes 없이 실행하지 않음", file=sys.stderr)
        return

    t0 = now_ms()
    resp = cs.call(cmd, **params)
    rc = 1
    if isinstance(resp, dict) and resp.get("jobid"):
        job = cs.wait_job(resp["jobid"], timeout_s=300)
        rc = 0 if job.get("jobstatus") == 1 else 1
        if rc:
            print(cs.redact(json.dumps(job, ensure_ascii=False)), file=sys.stderr)
    else:
        print(cs.redact(json.dumps(resp, ensure_ascii=False)), file=sys.stderr)
    t1 = now_ms()
    print(f"vm{a.action} {t0} {t1} {rc}")
    sys.exit(rc)


if __name__ == "__main__":
    main()
