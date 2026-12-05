#!/usr/bin/env bash
# cloud-init 렌더링 검사 (WSL에서 실행, API 호출 없음).
#
# 실제 루트 설정(locals.tf, variables.tf, cloudinit.tf, app-image.auto.tfvars)과 modules/cloudinit, config/를
# 임시 디렉터리에 복사하고, random_password 참조만 가짜 문자열로 바꾼 뒤 plan의 출력값으로 렌더링 결과를 받는다.
# provider·자원이 없으므로 CloudStack API를 부르지 않는다. 결과는 check.py가 YAML 파싱·bash -n·크기로 검사한다.
#
# 사용: bash tests/cloudinit/render.sh [web_count] [덤프 디렉터리]   (기본 2, 덤프 안 함)
#       REPLICAS=false 를 주면 5B 복제본(redis-2·db-2·Sentinel)을 끈 구성으로 렌더링한다.
#       FRONTEND_IMAGE=<이미지> 를 주면 프론트를 켠 구성(경로 분리)으로 렌더링한다.
#       METADATA_BLOCK=false 를 주면 user_data 노출 완화(비root 메타데이터 차단)를 끈 구성으로 렌더링한다.
#       덤프에는 가짜 비밀번호만 들어간다. 저장소 밖(임시 디렉터리)에 둔다.
set -euo pipefail

repo="$(cd "$(dirname "$0")/../.." && pwd)"
web_count="${1:-2}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

mkdir -p "$work/terraform/modules"
cp "$repo"/terraform/{locals.tf,variables.tf,cloudinit.tf,app-image.auto.tfvars} "$work/terraform/"
cp -r "$repo/terraform/modules/cloudinit" "$work/terraform/modules/"
cp -r "$repo/config" "$work/config"
cp "$repo/terraform/terraform.tfvars.example" "$work/terraform/fake.tfvars"

# 비밀번호 → 눈에 띄는 가짜 값 (렌더링 결과에서 위치 확인용)
sed -i -E 's/random_password\.([a-z_]+)\.result/"FAKE-\1-PASSWORD"/g' "$work/terraform/cloudinit.tf"

cat > "$work/terraform/render_outputs.tf" <<'TF'
output "rendered" {
  value = {
    web        = [for m in module.cloudinit_web : { user_data = nonsensitive(m.user_data), script = m.script }]
    redis      = [for m in module.cloudinit_redis : { user_data = nonsensitive(m.user_data), script = m.script }]
    db         = [{ user_data = nonsensitive(module.cloudinit_db.user_data), script = module.cloudinit_db.script }]
    db_replica = [for m in module.cloudinit_db_replica : { user_data = nonsensitive(m.user_data), script = m.script }]
    monitoring = [{ user_data = nonsensitive(module.cloudinit_monitoring.user_data), script = module.cloudinit_monitoring.script }]
    loadgen    = [{ user_data = nonsensitive(module.cloudinit_loadgen.user_data), script = module.cloudinit_loadgen.script }]
  }
}
TF

cd "$work/terraform"
terraform init -input=false -no-color > /dev/null
terraform plan -input=false -no-color -var-file=fake.tfvars -var "web_count=$web_count" -var "name_prefix=render-test" -var "frontend_image=${FRONTEND_IMAGE:-}" -var "redis_replica_enabled=${REPLICAS:-true}" -var "db_replica_enabled=${REPLICAS:-true}" -var "metadata_block_enabled=${METADATA_BLOCK:-true}" -out=render.tfplan > /dev/null
terraform show -json render.tfplan > "$work/plan.json"
python3 "$repo/tests/cloudinit/check.py" "$work/plan.json" "$repo/terraform/modules/cloudinit/scripts/lib.sh" ${2:+"$2"}
