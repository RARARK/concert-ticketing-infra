#!/usr/bin/env bash
# 컨테이너 이미지 취약점 스캔 (Trivy 고정 버전 컨테이너, 호스트 docker.sock은 마운트하지 않는다).
# 10주차 실습 기준: Trivy 버전 고정, docker.sock 미마운트 → 이미지를 docker save로 tar로 만든 뒤 tar만 스캔한다.
#
# 사용: tools/trivy-scan.sh <이미지:태그> <이름> [출력 디렉터리=security/results]
# 예:   docker build -t spike-web:spike-0.1.0 terraform/spike/app
#       tools/trivy-scan.sh spike-web:spike-0.1.0 spike-web-trixie
# 결과: <출력>/<이름>.json (원본, .gitignore 대상), 표준 출력에 심각도별 개수·CRITICAL 목록·이미지 digest
set -euo pipefail

image="${1:?이미지:태그}"
name="${2:?결과 이름}"
here="$(cd "$(dirname "$0")/.." && pwd)"
out="${3:-$here/security/results}"
trivy_image="aquasec/trivy:0.76.1"

mkdir -p "$out/cache"
docker image inspect "$image" > /dev/null
docker save "$image" -o "$out/$name.tar"

# Git Bash(Windows)에서는 Docker 볼륨에 Windows 경로가 필요하다
host_out="$out"
if command -v cygpath > /dev/null 2>&1; then host_out="$(cygpath -w "$out")"; fi

MSYS_NO_PATHCONV=1 docker run --rm -v "$host_out:/work" -e TRIVY_CACHE_DIR=/work/cache "$trivy_image" \
  image --input "/work/$name.tar" --scanners vuln --format json --output "/work/$name.json" --quiet
rm -f "$out/$name.tar"

# Windows에서는 python3가 스토어 바로가기일 수 있어 실제로 실행되는 것을 고른다
py=python3
"$py" -c "" 2> /dev/null || py=python
"$py" - "$out/$name.json" "$image" "$(docker image inspect "$image" --format '{{.Id}}')" <<'EOF'
import collections, json, sys
path, image, image_id = sys.argv[1:4]
r = json.load(open(path, encoding="utf-8"))
sev = collections.Counter(v["Severity"] for res in r.get("Results", []) for v in (res.get("Vulnerabilities") or []))
os_ = r.get("Metadata", {}).get("OS", {})
print(f"image: {image} ({image_id[:19]})  trivy: {r.get('Trivy', {}).get('Version')}  OS: {os_.get('Family')} {os_.get('Name')}")
print("severity:", {k: sev.get(k, 0) for k in ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN")})
for res in r.get("Results", []):
    for v in res.get("Vulnerabilities") or []:
        if v["Severity"] == "CRITICAL":
            print(f"  CRITICAL {v['VulnerabilityID']} {v['PkgName']} {v['InstalledVersion']} fixed={v.get('FixedVersion') or '-'}")
print(f"원본: {path}")
EOF
