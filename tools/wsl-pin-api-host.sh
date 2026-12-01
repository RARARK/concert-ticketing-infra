#!/usr/bin/env bash
# WSL에서 CloudStack API 호스트를 IPv4로 고정한다 (WSL DNS의 IPv6(AAAA) 조회 지연 회피).
#
# 배경 (2026-12-02 실측): WSL DNS 터널에서 API 호스트 AAAA 조회가 약 10초 지연 후 실패, A 조회는 25ms,
#   Windows는 14ms. provider(Go)가 'i/o timeout'으로 실패해 destroy가 전부 실패했다.
#   /etc/hosts에 이름이 있으면 glibc·Go 모두 DNS 질의 없이 그 주소를 쓴다 (nsswitch: hosts: files dns).
#
# 사용 (WSL에서, apply·revert는 sudo 비밀번호 필요):
#   tools/wsl-pin-api-host.sh show    [tfvars]   바꿀 내용만 출력 (변경 없음)
#   tools/wsl-pin-api-host.sh apply   [tfvars]   백업 후 적용
#   tools/wsl-pin-api-host.sh verify  [tfvars]   조회 시간·고정 IP와 Windows DNS 일치 확인
#   tools/wsl-pin-api-host.sh revert             백업으로 되돌림 (이후 PowerShell에서 wsl --shutdown 권장)
#
# 바꾸는 것 (apply):
#   1) /etc/wsl.conf 에 [network] generateHosts = false 추가
#      → WSL이 시작할 때 /etc/hosts를 다시 만들지 않는다 (안 하면 다음 재시작 때 고정이 사라진다)
#   2) /etc/hosts 끝에 "<IPv4> <API 호스트>  # spike-pin ..." 한 줄 추가
#   백업: /etc/hosts.bak-spike-pin, /etc/wsl.conf.bak-spike-pin (이미 있으면 덮어쓰지 않음)
set -euo pipefail

mode="${1:?show|apply|verify|revert}"
tfvars="${2:-/mnt/c/Users/ksi06/projects/concert-ticketing-infra/terraform/spike/terraform.tfvars}"
tag="spike-pin: WSL AAAA DNS delay workaround"
bak_hosts=/etc/hosts.bak-spike-pin
bak_conf=/etc/wsl.conf.bak-spike-pin

api_host() { sed -nE 's#^\s*api_url\s*=\s*"https://([^/:"]+).*#\1#p' "$tfvars"; }
# Windows 쪽 DNS로 IPv4 조회 (WSL interop). /etc/hosts 고정과 무관한 기준값
win_ipv4() {
  powershell.exe -NoProfile -Command \
    "([System.Net.Dns]::GetHostAddresses('$1') | Where-Object { \$_.AddressFamily -eq 'InterNetwork' } | Select-Object -First 1).IPAddressToString" \
    2>/dev/null | tr -d '\r'
}
ms() { local s=$(date +%s%3N); timeout 12 "$@" > /dev/null 2>&1; echo "rc=$? $(( $(date +%s%3N) - s ))ms"; }

case "$mode" in
  show|apply)
    host=$(api_host); [ -n "$host" ] || { echo "tfvars에서 api_url 호스트를 찾지 못함" >&2; exit 1; }
    ip=$(win_ipv4 "$host")
    [[ "$ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Windows DNS로 IPv4를 얻지 못함 (VPN 확인)" >&2; exit 1; }
    line="$ip $host  # $tag $(date +%F)"
    echo "== /etc/wsl.conf 에 추가할 내용"
    if grep -qE '^\s*generateHosts\s*=\s*false' /etc/wsl.conf 2>/dev/null; then echo "(이미 generateHosts = false)"; else printf '\n[network]\ngenerateHosts = false\n'; fi
    echo "== /etc/hosts 에 추가할 줄"
    if grep -q "$tag" /etc/hosts; then echo "(이미 고정 줄이 있음 — 바꾸려면 revert 후 다시 apply)"; else echo "$line"; fi
    [ "$mode" = show ] && { echo "(show: 아무것도 바꾸지 않았다)"; exit 0; }
    [ -e "$bak_hosts" ] || sudo cp -p /etc/hosts "$bak_hosts"
    [ -e "$bak_conf" ] || sudo cp -p /etc/wsl.conf "$bak_conf"
    grep -qE '^\s*generateHosts\s*=\s*false' /etc/wsl.conf || printf '\n[network]\ngenerateHosts = false\n' | sudo tee -a /etc/wsl.conf > /dev/null
    grep -q "$tag" /etc/hosts || echo "$line" | sudo tee -a /etc/hosts > /dev/null
    echo "적용 완료. 백업: $bak_hosts, $bak_conf"
    "$0" verify "$tfvars"
    ;;
  verify)
    host=$(api_host)
    pinned=$(awk -v h="$host" -v t="spike-pin" '$2==h && index($0,t){print $1}' /etc/hosts | head -1)
    echo "고정 여부: $([ -n "$pinned" ] && echo 있음 || echo 없음)"
    echo "generateHosts=false: $(grep -qE '^\s*generateHosts\s*=\s*false' /etc/wsl.conf && echo 예 || echo 아니오)"
    # 측정 기준: Go(provider)·curl 등은 getaddrinfo(AF_UNSPEC) 방식이라 /etc/hosts에서 주소를 하나라도 찾으면 DNS를 묻지 않는다.
    # 'getent hosts'는 AF_INET6를 먼저 찾아 hosts에 IPv6가 없으면 DNS(AAAA)로 넘어가므로 느리게 나오지만 실제 조건이 아니다.
    echo "조회 시간 — getaddrinfo 기본(getent ahosts): $(ms getent ahosts "$host"), IPv4: $(ms getent ahostsv4 "$host")"
    if [ -n "$pinned" ]; then
      w=$(win_ipv4 "$host")
      if [ "$w" = "$pinned" ]; then echo "고정 IP와 Windows DNS 결과: 일치"; else echo "고정 IP와 Windows DNS 결과: **불일치** (API IP가 바뀌었을 수 있음 → revert 후 다시 apply)"; exit 3; fi
    fi
    ;;
  revert)
    if [ -e "$bak_hosts" ]; then sudo cp -p "$bak_hosts" /etc/hosts; else sudo sed -i "/$tag/d" /etc/hosts; fi
    if [ -e "$bak_conf" ]; then sudo cp -p "$bak_conf" /etc/wsl.conf; fi
    sudo rm -f "$bak_hosts" "$bak_conf"
    echo "되돌림 완료. Windows PowerShell에서 'wsl --shutdown' 후 다시 열면 WSL이 /etc/hosts를 다시 자동 생성한다"
    ;;
  *) echo "show|apply|verify|revert" >&2; exit 2 ;;
esac
