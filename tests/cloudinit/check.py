"""render.sh가 만든 plan JSON에서 역할별 cloud-config를 꺼내 검사한다.

- YAML 파싱 (#cloud-config 헤더, 필수 키)
- write_files의 각 파일: 스크립트는 bash -n, YAML 설정(prometheus·grafana)은 파싱
- provision.sh·lib.sh bash -n, set -x 없음
- 크기 보고 (바이트, base64 인코딩 후 크기)
"""
import base64
import json
import re
import subprocess
import sys

import yaml

REQUIRED_KEYS = {"ssh_pwauth", "ssh_authorized_keys", "apt", "bootcmd", "write_files", "runcmd"}


def bash_n(name, text):
    r = subprocess.run(["bash", "-n"], input=text, text=True, capture_output=True)
    if r.returncode != 0:
        raise SystemExit(f"BAD {name}: bash -n 실패\n{r.stderr}")
    if re.search(r"^\s*set\s+(-[a-wyz]*x|-o\s+xtrace)", text, re.M):
        raise SystemExit(f"BAD {name}: set -x 사용 (비밀번호 노출 위험)")


def check(name, user_data, script):
    assert user_data.startswith("#cloud-config\n"), f"{name}: #cloud-config 헤더 없음"
    doc = yaml.safe_load(user_data)
    missing = REQUIRED_KEYS - set(doc)
    assert not missing, f"{name}: 키 없음 {missing}"
    files = {f["path"]: f for f in doc["write_files"]}
    assert files["/usr/local/sbin/provision.sh"]["content"] == script, f"{name}: provision.sh 내용 불일치"
    bash_n(f"{name}/provision.sh", script)
    for path, f in files.items():
        if path.endswith((".yml", ".yaml")):
            yaml.safe_load(f["content"])
    secret_files = sorted(p for p, f in files.items() if "FAKE-" in f["content"])
    for p in secret_files:
        assert files[p]["permissions"] == "0600", f"{name}: 비밀번호 파일 {p} 권한이 0600이 아님"
    raw = len(user_data.encode())
    b64 = len(base64.b64encode(user_data.encode()))
    print(f"ok  {name:12s} {raw:6d} B (base64 {b64:6d} B)  write_files {len(files):2d}  비밀번호 파일 {secret_files or '-'}")
    return doc


def dump(out_dir, name, user_data):
    import os
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, f"{name}.yaml"), "w", encoding="utf-8") as f:
        f.write(user_data)


def main(plan_path, lib_path, out_dir=None):
    plan = json.load(open(plan_path, encoding="utf-8"))
    rendered = plan["planned_values"]["outputs"]["rendered"]["value"]
    lib = open(lib_path, encoding="utf-8").read()
    bash_n("lib.sh", lib)
    docs = {}
    for i, w in enumerate(rendered["web"]):
        docs[f"web-{i + 1}"] = check(f"web-{i + 1}", w["user_data"], w["script"])
        if out_dir:
            dump(out_dir, f"web-{i + 1}", w["user_data"])
    for role in ("redis", "db", "monitoring", "loadgen"):
        docs[role] = check(role, rendered[role]["user_data"], rendered[role]["script"])
        if out_dir:
            dump(out_dir, role, rendered[role]["user_data"])
    # 사람 확인용 요약: ufw 규칙
    for name, doc in docs.items():
        rules = next(f["content"] for f in doc["write_files"] if f["path"] == "/etc/provision/ufw.rules")
        print(f"    {name:12s} ufw: " + "; ".join(r for r in rules.strip().splitlines()))


if __name__ == "__main__":
    main(*sys.argv[1:4])
