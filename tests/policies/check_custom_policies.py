"""Checkov 사용자 정의 정책 자체 시험: fixtures/violations.tf에 대한 Checkov JSON 결과를 기대값과 비교한다.

사용: checkov -d tests/policies/fixtures --external-checks-dir terraform/policies \
        --check CKV_DKU_1,CKV_DKU_2,CKV_DKU_3,CKV_DKU_4,CKV_DKU_5 -o json --soft-fail > result.json
      python tests/policies/check_custom_policies.py result.json
"""
import json
import sys

EXPECTED = {
    ("CKV_DKU_1", "cloudstack_firewall.bad_open"): "FAILED",
    ("CKV_DKU_1", "cloudstack_firewall.good_vpn"): "PASSED",
    ("CKV_DKU_2", "cloudstack_service_offering.bad_large"): "FAILED",
    ("CKV_DKU_2", "cloudstack_service_offering.good_small"): "PASSED",
    ("CKV_DKU_3", "cloudstack_egress_firewall.bad_all"): "FAILED",
    ("CKV_DKU_3", "cloudstack_egress_firewall.good_tcp"): "PASSED",
    ("CKV_DKU_3", "cloudstack_egress_firewall.bad_full_range"): "FAILED",
    ("CKV_DKU_4", "cloudstack_firewall.bad_ssh_wide"): "FAILED",
    ("CKV_DKU_4", "cloudstack_firewall.bad_ssh_var_default"): "FAILED",
    ("CKV_DKU_4", "cloudstack_firewall.good_ssh_var"): "PASSED",
    ("CKV_DKU_4", "cloudstack_firewall.good_vpn"): "PASSED",
    ("CKV_DKU_4", "cloudstack_firewall.good_http"): "PASSED",
    ("CKV_DKU_5", "cloudstack_firewall.bad_redis_port"): "FAILED",
    ("CKV_DKU_5", "cloudstack_firewall.bad_port_range"): "FAILED",
    ("CKV_DKU_5", "cloudstack_port_forward.bad_db_forward"): "FAILED",
    ("CKV_DKU_5", "cloudstack_loadbalancer_rule.bad_app_lb"): "FAILED",
    ("CKV_DKU_5", "cloudstack_firewall.good_http"): "PASSED",
    ("CKV_DKU_5", "cloudstack_port_forward.good_ssh_forward"): "PASSED",
    ("CKV_DKU_5", "cloudstack_loadbalancer_rule.good_http_lb"): "PASSED",
}


def main(path):
    data = json.load(open(path, encoding="utf-8"))
    reports = data if isinstance(data, list) else [data]
    actual = {}
    for rep in reports:
        res = rep.get("results", {})
        for status, key in (("PASSED", "passed_checks"), ("FAILED", "failed_checks")):
            for c in res.get(key, []):
                resource = c["resource"].removeprefix("data.")
                actual[(c["check_id"], resource)] = status
    ok = True
    for k, want in EXPECTED.items():
        got = actual.get(k, "MISSING")
        mark = "ok " if got == want else "BAD"
        ok &= got == want
        print(f"{mark} {k[0]} {k[1]}: expected {want}, got {got}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1])
