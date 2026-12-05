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
        if path.endswith(".sh") and path != "/usr/local/sbin/provision.sh":
            bash_n(f"{name}{path}", f["content"])
    secret_files = sorted(p for p, f in files.items() if "FAKE-" in f["content"])
    for p in secret_files:
        assert files[p]["permissions"] == "0600", f"{name}: 비밀번호 파일 {p} 권한이 0600이 아님"
    raw = len(user_data.encode())
    b64 = len(base64.b64encode(user_data.encode()))
    print(f"ok  {name:12s} {raw:6d} B (base64 {b64:6d} B)  write_files {len(files):2d}  비밀번호 파일 {secret_files or '-'}")
    return doc


def file_of(doc, path):
    return next((f["content"] for f in doc["write_files"] if f["path"] == path), None)


def check_5b(docs):
    """5B 구성 일관성: Sentinel 3곳·같은 마스터, 앱 env의 Sentinel 목록, db-2 백업·pgpass. 복제본을 끈 구성이면 없어야 한다."""
    replicas = "redis-2" in docs
    sentinel_hosts = sorted(n for n, d in docs.items() if file_of(d, "/etc/provision/sentinel.conf"))
    if not replicas:
        assert not sentinel_hosts, f"복제본 끔인데 Sentinel 설정이 있음: {sentinel_hosts}"
        assert "db-2" not in docs, "redis 복제본만 끈 구성은 검사하지 않음 (REPLICAS는 둘을 같이 바꾼다)"
        print("    5B: 복제본 끔 → Sentinel·db-2 없음 확인")
        return
    assert sentinel_hosts == ["redis-1", "redis-2", "web-1"], f"Sentinel 위치: {sentinel_hosts}"
    monitors = set()
    for n in sentinel_hosts:
        conf = file_of(docs[n], "/etc/provision/sentinel.conf")
        m = re.search(r"^sentinel monitor (\S+) (\S+) 6379 2$", conf, re.M)
        assert m, f"{n}: sentinel monitor 줄 (quorum 2) 없음"
        monitors.add(m.groups())
        ann = re.search(r"^sentinel announce-ip (\S+)$", conf, re.M).group(1)
        assert re.search(rf"^bind 127\.0\.0\.1 {re.escape(ann)}$", conf, re.M), f"{n}: bind와 announce-ip 불일치"
        assert "requirepass FAKE-redis_sentinel-PASSWORD" in conf, f"{n}: Sentinel 비밀번호"
        assert "sentinel auth-pass mymaster FAKE-redis-PASSWORD" in conf, f"{n}: auth-pass"
    assert len(monitors) == 1, f"Sentinel마다 마스터가 다름: {monitors}"
    sentinels = None
    for n, d in docs.items():
        if n.startswith("web-"):
            env = file_of(d, "/etc/concert/app.env")
            s = re.search(r"^REDIS_SENTINELS=(\S+)$", env, re.M)
            assert s and len(s.group(1).split(",")) == 3, f"{n}: REDIS_SENTINELS 3개 아님"
            sentinels = sentinels or s.group(1)
            assert s.group(1) == sentinels, f"{n}: web마다 Sentinel 목록이 다름"
            for k in ("REDIS_SENTINEL_MASTER=mymaster", "QUEUE_ENABLED=true", "HOLD_TTL_SECONDS=300",
                      "QUEUE_SESSION_SECONDS=600", "REDIS_MASTER_CHECK_SECONDS=1"):
                assert re.search(rf"^{k}$", env, re.M), f"{n}: app.env에 {k} 없음"
    assert "replicaof " in file_of(docs["redis-2"], "/usr/local/sbin/provision.sh"), "redis-2 provision에 replicaof 없음"
    assert "replicaof " not in file_of(docs["redis-1"], "/usr/local/sbin/provision.sh"), "redis-1에 replicaof"
    assert "replicaof" not in file_of(docs["redis-2"], "/etc/redis/concert.conf"), "replicaof가 include 파일에 있음"
    d2 = docs["db-2"]
    for p in ("/etc/provision/pgpass", "/usr/local/sbin/pg-backup.sh", "/etc/provision/concert-backup.cron"):
        assert file_of(d2, p), f"db-2: {p} 없음"
    assert file_of(docs["db-1"], "/etc/provision/pg-hba-concert.conf") == file_of(d2, "/etc/provision/pg-hba-concert.conf"), \
        "db-1·db-2 pg_hba가 다름"
    print(f"    5B: Sentinel {sentinel_hosts} 마스터 {monitors.pop()[1]}, 앱 REDIS_SENTINELS={sentinels}")


def check_metadata_block(docs, lib):
    """user_data 노출 완화 (S1): 기본은 모든 VM에 표시 파일, METADATA_BLOCK=false면 어느 VM에도 없음.
    lib.sh의 setup_ufw가 표시 파일을 보고 block_metadata를 부르고, 규칙은 비root(owner ≠ 0)·80·8080 거부여야 한다."""
    import os
    want = os.environ.get("METADATA_BLOCK", "true") != "false"
    have = sorted(n for n, d in docs.items() if file_of(d, "/etc/provision/metadata-block") is not None)
    if want:
        assert have == sorted(docs), f"메타데이터 차단 표시 파일이 없는 VM: {sorted(set(docs) - set(have))}"
    else:
        assert not have, f"METADATA_BLOCK=false인데 표시 파일이 있음: {have}"
    for s in ("block_metadata || return 1", "--dports 80,8080", "-m owner ! --uid-owner 0", "ufw-before-output"):
        assert s in lib, f"lib.sh에 '{s}' 없음"
    for n, d in docs.items():
        assert "block_metadata" in file_of(d, "/usr/local/lib/provision-lib.sh"), f"{n}: 렌더링된 lib에 block_metadata 없음"
    print(f"    메타데이터 차단: {'모든 VM ' + str(len(have)) + '대' if want else '끔'}")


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
    # 역할 → VM 이름 (db_replica의 첫 번째 = db-2)
    names = {"web": "web-{}", "redis": "redis-{}", "db": "db-{}", "db_replica": "db-{}",
             "monitoring": "monitoring", "loadgen": "loadgen"}
    for role, fmt in names.items():
        for i, r in enumerate(rendered[role]):
            name = fmt.format(i + 2 if role == "db_replica" else i + 1)
            docs[name] = check(name, r["user_data"], r["script"])
            if out_dir:
                dump(out_dir, name, r["user_data"])
    check_5b(docs)
    check_metadata_block(docs, lib)
    # 사람 확인용 요약: ufw 규칙
    for name, doc in docs.items():
        rules = next(f["content"] for f in doc["write_files"] if f["path"] == "/etc/provision/ufw.rules")
        print(f"    {name:12s} ufw: " + "; ".join(r for r in rules.strip().splitlines()))


if __name__ == "__main__":
    main(*sys.argv[1:4])
