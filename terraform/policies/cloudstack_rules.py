"""프로젝트 사용자 정의 Checkov 정책 (CloudStack provider용).

CKV_DKU_1  cloudstack_firewall: 인바운드 규칙에 0.0.0.0/0 (전체 허용) 금지
CKV_DKU_2  data cloudstack_service_offering: 컴퓨트 오퍼링은 Small·Medium만 허용 (자원 한도·기획서 기준)
CKV_DKU_3  cloudstack_egress_firewall: protocol "all" (모든 프로토콜 허용) 금지

변수·로컬값이 해석되지 않아 판단할 수 없으면 UNKNOWN을 돌려준다 (통과도 실패도 아님).
"""

import re

from checkov.common.models.enums import CheckCategories, CheckResult
from checkov.terraform.checks.data.base_check import BaseDataCheck
from checkov.terraform.checks.resource.base_resource_check import BaseResourceCheck

OPEN_CIDRS = {"0.0.0.0/0", "::/0"}
ALLOWED_OFFERINGS = {"Small", "Medium"}


def _unwrap(value):
    """Checkov는 HCL 값을 한 겹 리스트로 감싸 준다: [x] -> x"""
    while isinstance(value, list) and len(value) == 1 and isinstance(value[0], list):
        value = value[0]
    return value


def _unresolved(value):
    return isinstance(value, str) and ("${" in value or value.startswith(("var.", "local.")))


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
            name="CloudStack egress 방화벽에 모든 프로토콜(all) 허용을 쓰지 않는다",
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
        return CheckResult.PASSED


check_firewall = FirewallNoOpenIngress()
check_offering = ServiceOfferingSmallOrMedium()
check_egress = EgressNoAllProtocol()
