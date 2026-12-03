#!/usr/bin/env bash
# Grafana 대시보드를 monitoring VM에 넣는다 (4단계 지시서 3-1). Windows Git Bash에서 실행한다.
#
# 사용: tools/grafana-dashboards.sh push    대시보드 프로비저닝 파일을 넣고 Grafana가 읽었는지 확인
#       tools/grafana-dashboards.sh check   Grafana에 대시보드가 있는지만 확인
#
# user_data가 아니라 SSH로 넣는다 (user_data 크기·비밀번호 노출 범위를 늘리지 않음).
# → **E 재구축 뒤에는 push를 다시 실행한다.**
# 넣는 곳: /etc/grafana/provisioning/dashboards/concert.yml (provider), …/dashboards/json/*.json
# provider 파일이 처음 생기면 Grafana를 재시작한다(약 10초, 측정 중에는 실행하지 않는다). 이후 JSON만 바뀌면
# updateIntervalSeconds(30초) 안에 다시 읽는다.
# 확인은 VM 안에서 admin 계정으로 API를 부른다. 비밀번호는 VM의 grafana.env(root 0600)에서 읽어 curl 설정을
# 표준 입력으로 넘기며, 명령줄·출력·이 PC에 남기지 않는다.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
. "$here/ct-env.sh"
src="$CT_REPO/config/grafana"
uid=concert-s2

die() { echo "grafana-dashboards: $*" >&2; exit 2; }

# VM에서 실행: 대시보드 API 확인 (provisioned 여부와 build 해시). 인자: uid, 최대 대기 초, 기대 build 해시(-면 안 봄)
# JSON만 바뀐 push는 Grafana가 updateIntervalSeconds(30초) 안에 다시 읽으므로 해시가 맞을 때까지 기다린다
# (패널 수로 비교했더니 수가 같은 변경에서 옛 대시보드로 OK가 났음, 2026-12-03)
# shellcheck disable=SC2016  # VM에서 확장
remote_check='
uid="$1"; wait_s="$2"; want="${3:--}"
pw=$(sed -n "s/^GF_SECURITY_ADMIN_PASSWORD=//p" /etc/concert/grafana.env)
[ -n "$pw" ] || { echo "FAIL grafana.env에 비밀번호 없음"; exit 1; }
for _ in $(seq 1 "$wait_s"); do
  out=$(printf "user = \"admin:%s\"\n" "$pw" | curl -s -m 3 -K - "http://127.0.0.1:3000/api/dashboards/uid/$uid" || true)
  case "$out" in
    *"\"provisioned\":true"*)
      got=$(echo "$out" | python3 -c "import json,re,sys; d=json.load(sys.stdin)[\"dashboard\"]; m=re.search(r\"build (\w+)\", d.get(\"description\", \"\")); print(len(d[\"panels\"]), m.group(1) if m else \"-\")")
      if [ "$want" = - ] || [ "${got#* }" = "$want" ]; then
        echo "OK 대시보드 $uid 패널 ${got% *} build ${got#* }"
        exit 0
      fi ;;
  esac
  sleep 1
done
echo "FAIL 대시보드 $uid 없음 또는 build가 $want이 아님 (Grafana 로그: sudo docker logs grafana 2>&1 | grep -i provision)"
exit 1
'

cmd_check() {
  local want
  want=$(python -c "import json,re,sys; print(re.search(r'build (\w+)', json.load(open(sys.argv[1], encoding='utf-8'))['description']).group(1))" "$src/dashboards/$uid.json")
  ct_ssh monitoring "sudo bash -c '$remote_check' _ $uid ${1:-5} $want"
}

cmd_push() {
  # 생성기와 JSON이 맞는지 (JSON을 손으로 고쳤거나 생성기를 고치고 다시 안 돌린 경우)
  local tmp
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' RETURN
  cp "$src/build_dashboard.py" "$tmp/"
  PYTHONIOENCODING=utf-8 python "$tmp/build_dashboard.py" > /dev/null
  cmp -s "$tmp/dashboards/$uid.json" "$src/dashboards/$uid.json" \
    || die "dashboards/$uid.json이 생성기 결과와 다르다: python config/grafana/build_dashboard.py 후 다시"
  python -c "import json,sys; json.load(open(sys.argv[1], encoding='utf-8'))" "$src/dashboards/$uid.json"

  ct_ssh monitoring "rm -rf ~/grafana-dash && mkdir -p ~/grafana-dash"
  ct_scp_to monitoring "$src/dashboards.yml" grafana-dash/concert.yml
  ct_scp_to monitoring "$src/dashboards/$uid.json" "grafana-dash/$uid.json"
  # shellcheck disable=SC2016  # VM에서 확장
  ct_ssh monitoring 'sudo bash -s' << EOF
set -eu
d=/etc/grafana/provisioning/dashboards
new=no
[ -f \$d/concert.yml ] || new=yes
install -d -o root -g root -m 0755 \$d \$d/json
install -o root -g root -m 0644 ~ubuntu/grafana-dash/concert.yml \$d/concert.yml
install -o root -g root -m 0644 ~ubuntu/grafana-dash/$uid.json \$d/json/$uid.json
rm -rf ~ubuntu/grafana-dash
if [ "\$new" = yes ]; then
  echo "provider 처음 설치 → Grafana 재시작"
  docker restart grafana > /dev/null
  for _ in \$(seq 1 60); do curl -fs -m 2 http://127.0.0.1:3000/api/health > /dev/null && break; sleep 1; done
fi
EOF
  cmd_check 60
}

case "${1:-}" in
  push) ct_load; cmd_push ;;
  check) ct_load; cmd_check ;;
  *) die "사용: push | check" ;;
esac
