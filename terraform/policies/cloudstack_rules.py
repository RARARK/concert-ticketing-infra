"""프로젝트 사용자 정의 Checkov 정책 (CloudStack provider용).

CKV_DKU_1  cloudstack_firewall: 인바운드 규칙에 0.0.0.0/0 (전체 허용) 금지
CKV_DKU_2  data cloudstack_service_offering: 컴퓨트 오퍼링은 Small·Medium만 허용 (자원 한도·기획서 기준)
CKV_DKU_3  cloudstack_egress_firewall: protocol "all" (모든 프로토콜 허용)과 전체 포트 범위(1-65535 등) 금지
CKV_DKU_4  cloudstack_firewall: 공용 SSH 포트 범위(2201~2250)와 겹치는 규칙의 출발지는 VPN SNAT 주소(10.0.0.10/32) 하나만
CKV_DKU_5  cloudstack_firewall·port_forward·loadbalancer_rule: 내부 전용 포트(6379·5432·8000·9090·3000)를 공용 IP에 열지 않는다

변수·로컬값이 해석되지 않아 판단할 수 없으면 UNKNOWN을 돌려준다 (통과도 실패도 아님).
단 CKV_DKU_4는 잠금 대상(SSH)이므로 해석되지 않은 출발지를 FAILED로 본다 (확인할 수 없으면 막는다).
"""

import re

from checkov.common.models.enums import CheckCategories, CheckResult
from checkov.terraform.checks.data.base_check import BaseDataCheck
from checkov.terraform.checks.resource.base_resource_check import BaseResourceCheck

OPEN_CIDRS = {"0.0.0.0/0", "::/0"}
ALLOWED_OFFERINGS = {"Small", "Medium"}
SSH_PUBLIC_PORTS = (2201, 2250)
SSH_ALLOWED_CIDRS = {"10.0.0.10/32"}
INTERNAL_PORTS = {6379, 5432, 8000, 9090, 3000}


def _unwrap(value):
    """Checkov는 HCL 값을 한 겹 리스트로 감싸 준다: [x] -> x"""
    while isinstance(value, list) and len(value) == 1 and isinstance(value[0], list):
        value = value[0]
    return value


def _unresolved(value):
    return isinstance(value, str) and ("${" in value or value.startswith(("var.", "local.", "module.")))


def _as_list(value):
    value = _unwrap(value)
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _port_range(spec):
    """'80' -> (80, 80), '2201-2250' -> (2201, 2250), 해석 불가 -> None"""
    m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", str(spec))
    if not m:
        return None
    lo = int(m.group(1))
    return lo, int(m.group(2) or lo)


def _overlaps(a, b):
    return a[0] <= b[1] and b[0] <= a[1]


class FirewallNoOpenIngress(BaseResourceCheck):
    def __init__(self):
        super().__init__(
            name="CloudStack 인바운드 방화벽에 0.0.0.0/0을 허용하지 않는다",
            id="CKV_DKU_1",
            categories=[CheckCategories.NETWORKING],
            supported_resources=["cloudstack_firewall"],
        )

    def scan_resource_conf(self, conf):
        unknown = False
        for rule in conf.get("rule", []):
            cidrs = _unwrap(rule.get("cidr_list", []))
            if isinstance(cidrs, str):
                cidrs = [cidrs]
            for cidr in cidrs or []:
                if _unresolved(cidr):
                    unknown = True
                elif str(cidr).strip() in OPEN_CIDRS:
                    return CheckResult.FAILED
        return CheckResult.UNKNOWN if unknown else CheckResult.PASSED


class ServiceOfferingSmallOrMedium(BaseDataCheck):
    def __init__(self):
        super().__init__(
            name="컴퓨트 오퍼링은 Small 또는 Medium만 사용한다",
            id="CKV_DKU_2",
            categories=[CheckCategories.GENERAL_SECURITY],
            supported_data=["cloudstack_service_offering"],
        )

    def scan_data_conf(self, conf):
        for f in conf.get("filter", []):
            name = _unwrap(f.get("name", [None]))
            value = _unwrap(f.get("value", [None]))
            name = name[0] if isinstance(name, list) else name
            value = value[0] if isinstance(value, list) else value
            if name != "name":
                continue
            if value is None or _unresolved(value):
                return CheckResult.UNKNOWN
            # filter 값은 정규식이다. 앵커를 떼고 정확히 허용 목록의 이름인지 본다.
            plain = re.sub(r"^\^|\$$", "", str(value))
            return CheckResult.PASSED if plain in ALLOWED_OFFERINGS else CheckResult.FAILED
        return CheckResult.UNKNOWN


class EgressNoAllProtocol(BaseResourceCheck):
    def __init__(self):
        super().__init__(
            name="CloudStack egress 방화벽에 모든 프로토콜(all)·전체 포트 범위 허용을 쓰지 않는다",
            id="CKV_DKU_3",
            categories=[CheckCategories.NETWORKING],
            supported_resources=["cloudstack_egress_firewall"],
        )

    def scan_resource_conf(self, conf):
        for rule in conf.get("rule", []):
            proto = _unwrap(rule.get("protocol", [None]))
            proto = proto[0] if isinstance(proto, list) else proto
            if isinstance(proto, str) and proto.strip().lower() == "all":
                return CheckResult.FAILED
            # 전체 포트에 가까운 범위(1~65535 중 1024 이하 시작 + 65535 끝)도 사실상 전체 허용으로 본다
            for p in _as_list(rule.get("ports")):
                r = None if _unresolved(p) else _port_range(p)
                if r is not None and r[0] <= 1024 and r[1] >= 65535:
                    return CheckResult.FAILED
        return CheckResult.PASSED


class SshFirewallVpnOnly(BaseResourceCheck):
    def __init__(self):
        super().__init__(
            name="공용 SSH 포트(2201~2250) 방화벽 출발지는 VPN SNAT 주소(10.0.0.10/32)만 허용한다",
            id="CKV_DKU_4",
            categories=[CheckCategories.NETWORKING],
            supported_resources=["cloudstack_firewall"],
        )

    def scan_resource_conf(self, conf):
        for rule in conf.get("rule", []):
            ssh_rule = False
            for p in _as_list(rule.get("ports")):
                r = None if _unresolved(p) else _port_range(p)
                # 포트를 해석할 수 없으면 SSH 규칙일 수 있다고 본다
                if r is None or _overlaps(r, SSH_PUBLIC_PORTS):
                    ssh_rule = True
            if not ssh_rule:
                continue
            cidrs = [str(c).strip() for c in _as_list(rule.get("cidr_list"))]
            # 해석되지 않은 변수도 허용 목록에 없으므로 FAILED
            if not cidrs or any(c not in SSH_ALLOWED_CIDRS for c in cidrs):
                return CheckResult.FAILED
        return CheckResult.PASSED


class NoInternalPortsPublic(BaseResourceCheck):
    def __init__(self):
        super().__init__(
            name="내부 전용 포트(6379·5432·8000·9090·3000)를 공용 IP 방화벽·포트포워딩·LB에 열지 않는다",
            id="CKV_DKU_5",
            categories=[CheckCategories.NETWORKING],
            supported_resources=[
                "cloudstack_firewall",
                "cloudstack_port_forward",
                "cloudstack_loadbalancer_rule",
            ],
        )

    def scan_resource_conf(self, conf):
        specs = []
        for rule in conf.get("rule", []):
            specs += _as_list(rule.get("ports"))
        for fwd in conf.get("forward", []):
            specs += _as_list(fwd.get("public_port")) + _as_list(fwd.get("private_port"))
        specs += _as_list(conf.get("public_port")) + _as_list(conf.get("private_port"))
        unknown = False
        for p in specs:
            r = None if _unresolved(p) else _port_range(p)
            if r is None:
                unknown = True
            elif any(r[0] <= q <= r[1] for q in INTERNAL_PORTS):
                return CheckResult.FAILED
        return CheckResult.UNKNOWN if unknown else CheckResult.PASSED


check_firewall = FirewallNoOpenIngress()
check_offering = ServiceOfferingSmallOrMedium()
check_egress = EgressNoAllProtocol()
check_ssh_vpn = SshFirewallVpnOnly()
check_internal_ports = NoInternalPortsPublic()
