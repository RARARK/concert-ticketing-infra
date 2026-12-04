# shellcheck shell=bash
# shellcheck disable=SC2034,SC2153  # CT_* 변수는 ct_load에서 eval로 채운다
# 2단계 도구 공통: Terraform output에서 접속 정보를 읽고, 배포별 known_hosts로 SSH한다.
# Windows Git Bash에서 source한다 (VM SSH는 Windows에서만 되고, Terraform은 WSL에서 실행).
#
#   . tools/ct-env.sh            # 루트 terraform/ 출력 사용
#   ct_load                      # CT_* 변수 설정 (아래)
#   ct_ssh web-1 'hostname'      # VM 이름은 output ssh_ports의 키 (web-1, web-2, redis-1, db-1, monitoring, loadgen, 5B: redis-2, db-2)
#   ct_scp_to web-1 ./fault.sh fault.sh ; ct_scp_from loadgen results/x.csv ./x.csv
#   ct_forget web-1              # 그 VM을 -replace로 다시 만든 뒤: 그 VM의 호스트 키 항목만 지운다
#
# 정한 것 (지시서 2-11, 2026-12-03 사용자 결정)
#   - 공용 IP는 재구축마다 바뀔 수 있으므로 하드코딩하지 않고 매번 output에서 받는다 (작은 시험 확인)
#   - 호스트 키: 배포별 파일 ~/.ssh/known_hosts.concert.<network_id> + StrictHostKeyChecking=accept-new
#     (재구축하면 network_id가 바뀌어 새 파일을 쓴다). UserKnownHostsFile=/dev/null·StrictHostKeyChecking=no는 쓰지 않는다
#   - WSL 출력을 Windows에서 읽을 때 붙는 \r을 지운다 (작은 시험에서 URL이 깨진 사례)

CT_REPO="${CT_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
CT_WSL_REPO="${CT_WSL_REPO:-/mnt/c/Users/ksi06/projects/concert-ticketing-infra}"
CT_TF_DIR="${CT_TF_DIR:-terraform}"
CT_WSL_DISTRO="${CT_WSL_DISTRO:-Ubuntu-24.04}"

# terraform은 tools/tf-safe.sh로만 부른다 (출력 가림, plan 파일만 apply)
ct_tf() { MSYS_NO_PATHCONV=1 wsl.exe -d "$CT_WSL_DISTRO" -- bash "$CT_WSL_REPO/tools/tf-safe.sh" "$CT_WSL_REPO/$CT_TF_DIR" "$@"; }

# output을 읽어 CT_SSH_IP, CT_LB_IP, CT_NET_ID, CT_KNOWN_HOSTS, CT_WEBS(공백 구분),
# CT_PORT[<vm>], CT_IP[<vm>] 를 설정한다. 비밀번호 출력은 없고, sensitive 출력(user_data_sizes)은 읽지 않는다.
ct_load() {
  local json assigns
  json=$(ct_tf output -json | tr -d '\r') || { echo "ct_load: terraform output 실패" >&2; return 1; }
  assigns=$(printf '%s' "$json" | python -c '
import json, re, sys
o = json.load(sys.stdin)
need = ("network_id", "ssh_public_ip", "lb_public_ip", "ssh_ports", "private_ips")
miss = [k for k in need if k not in o]
if miss:
    sys.exit("output 없음: " + ", ".join(miss) + " (apply 전이거나 다른 디렉터리)")
ip = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
name = re.compile(r"^[a-z0-9-]+$")
def chk(v, pat, what):
    v = str(v)
    if not pat.match(v):
        sys.exit(f"이상한 값 ({what})")
    return v
print("CT_NET_ID=" + chk(o["network_id"]["value"], re.compile(r"^[0-9a-f-]{36}$"), "network_id"))
print("CT_SSH_IP=" + chk(o["ssh_public_ip"]["value"], ip, "ssh_public_ip"))
print("CT_LB_IP=" + chk(o["lb_public_ip"]["value"], ip, "lb_public_ip"))
webs = []
for k, v in o["ssh_ports"]["value"].items():
    k = chk(k, name, "vm 이름")
    print(f"CT_PORT[{k}]=" + chk(v, re.compile(r"^\d{4}$"), "ssh port"))
    if k.startswith("web-"):
        webs.append(k)
for k, v in o["private_ips"]["value"].items():
    n = chk(k, name, "vm 이름")
    print(f"CT_IP[{n}]=" + chk(v, ip, "private ip"))
print("CT_WEBS=\"" + " ".join(sorted(webs, key=lambda w: int(w.split("-")[1]))) + "\"")
') || return 1
  declare -gA CT_PORT=() CT_IP=()
  eval "$assigns"
  CT_KNOWN_HOSTS="$HOME/.ssh/known_hosts.concert.$CT_NET_ID"
  mkdir -p "$HOME/.ssh"
  touch "$CT_KNOWN_HOSTS"
  CT_SSH_OPT=(-o "UserKnownHostsFile=$CT_KNOWN_HOSTS" -o StrictHostKeyChecking=accept-new
    -o BatchMode=yes -o ConnectTimeout=10)
}

_ct_port() {
  local p="${CT_PORT[$1]:-}"
  [ -n "$p" ] || { echo "알 수 없는 VM: $1 (가능: ${!CT_PORT[*]})" >&2; return 1; }
  echo "$p"
}

ct_ssh() {
  local vm="$1" p
  shift
  p=$(_ct_port "$vm") || return 1
  ssh "${CT_SSH_OPT[@]}" -p "$p" "ubuntu@$CT_SSH_IP" "$@"
}

ct_scp_to() {   # ct_scp_to <vm> <로컬 파일> <원격 경로>
  local p
  p=$(_ct_port "$1") || return 1
  scp -q "${CT_SSH_OPT[@]}" -P "$p" "$2" "ubuntu@$CT_SSH_IP:$3"
}

ct_scp_from() { # ct_scp_from <vm> <원격 경로> <로컬 파일>
  local p
  p=$(_ct_port "$1") || return 1
  scp -q "${CT_SSH_OPT[@]}" -P "$p" "ubuntu@$CT_SSH_IP:$2" "$3"
}

ct_forget() {   # 같은 배포에서 VM 한 대를 -replace로 다시 만든 뒤 그 VM 항목만 지운다 (지시서 2-11 보완 2)
  local p
  p=$(_ct_port "$1") || return 1
  ssh-keygen -q -R "[$CT_SSH_IP]:$p" -f "$CT_KNOWN_HOSTS" > /dev/null
  echo "known_hosts에서 $1 ([ssh IP]:$p) 항목을 지웠다. 다음 접속 때 새 키를 저장한다"
}

ct_now_ms() { python -c "import time; print(int(time.time()*1000))"; }
