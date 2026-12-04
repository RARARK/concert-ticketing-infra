"""실제 코드(terraform/)에 대한 Checkov 결과에 edge 모듈 자원이 '평가되어' 들어 있는지 확인한다.

5B에서 알게 된 것 (2026-12-05): 5A 코드에서는 Checkov가 edge 모듈 자원을 아예 평가하지 않아도 "통과"로 끝났다
(실패가 없을 뿐, 결과에 그 자원이 없었다). 정책 자체 시험(fixtures)만으로는 이것을 잡지 못하므로,
실제 코드 결과에 꼭 있어야 하는 (정책, 자원) 쌍이 PASSED로 들어 있는지 본다. 하나라도 없거나 PASSED가 아니면 실패.

사용: checkov -d terraform --framework terraform --external-checks-dir terraform/policies \
        --var-file terraform/terraform.tfvars.example \
        --check CKV_DKU_1,CKV_DKU_2,CKV_DKU_3,CKV_DKU_4,CKV_DKU_5 -o json --soft-fail > real.json
      python tests/policies/check_real_coverage.py real.json

참고: CKV_DKU_5는 포트가 local·변수로만 정해지면 UNKNOWN을 돌려준다(정책 설계). edge의 firewall.ssh
(ports = local.ssh_port_span)와 port_forward.ssh는 Checkov 3.4.14에서 UNKNOWN이라 결과에 나오지 않는다 → 아래 목록에 넣지 않고
'UNKNOWN(결과 없음)'으로 출력만 한다. SSH 규칙의 출발지 잠금은 CKV_DKU_4(해석 불가 = FAILED)가 맡는다.
"""
import json
import sys

REQUIRED = {
    ("CKV_DKU_1", "module.edge.cloudstack_firewall.ssh"): "PASSED",
    ("CKV_DKU_4", "module.edge.cloudstack_firewall.ssh"): "PASSED",
    ("CKV_DKU_1", "module.edge.cloudstack_firewall.http"): "PASSED",
    ("CKV_DKU_4", "module.edge.cloudstack_firewall.http"): "PASSED",
    ("CKV_DKU_5", "module.edge.cloudstack_firewall.http"): "PASSED",
    ("CKV_DKU_5", "module.edge.cloudstack_loadbalancer_rule.http"): "PASSED",
    ("CKV_DKU_3", "module.edge.cloudstack_egress_firewall.this"): "PASSED",
}
# 결과가 없어도 되는 쌍 (UNKNOWN, 위 참고). 출력만 한다
INFO_ONLY = [
    ("CKV_DKU_5", "module.edge.cloudstack_firewall.ssh"),
    ("CKV_DKU_5", "module.edge.cloudstack_port_forward.ssh"),
]


def load(path):
    data = json.load(open(path, encoding="utf-8"))
    if isinstance(data, list):  # 프레임워크가 여럿이면 목록
        data = next((d for d in data if d.get("check_type") == "terraform"), {})
    res = data.get("results", {})
    got = {}
    for key, status in (("passed_checks", "PASSED"), ("failed_checks", "FAILED")):
        for c in res.get(key, []):
            got[(c["check_id"], c["resource"])] = status
    return got


def main():
    got = load(sys.argv[1])
    bad = 0
    for pair, want in sorted(REQUIRED.items()):
        have = got.get(pair, "결과 없음(평가 안 됨)")
        ok = have == want
        bad += not ok
        print(f"{'OK ' if ok else 'NG '} {pair[0]} {pair[1]}: {have} (기대 {want})")
    for pair in INFO_ONLY:
        print(f"참고 {pair[0]} {pair[1]}: {got.get(pair, 'UNKNOWN(결과 없음)')}")
    edge = sorted({r for (_, r) in got if r.startswith("module.edge.")})
    print(f"평가된 edge 자원 {len(edge)}개: {', '.join(edge) or '없음'}")
    if bad:
        sys.exit(f"실패 {bad}건: edge 모듈 자원이 Checkov에서 평가되지 않았거나 결과가 다르다")
    print("통과: 실제 코드에서 edge 모듈 자원이 평가되었다")


if __name__ == "__main__":
    main()
