# 비밀번호는 Terraform이 만든다 (지시서 2-7). 값이 남는 곳: state(커밋 금지), CloudStack user_data,
# VM 안 /var/lib/cloud/instance/user-data.txt(root만), docker inspect 환경변수. output으로 내보내지 않는다.
# 특수문자를 빼서 REDIS_URL·DATABASE_URL에 URL 인코딩 없이 넣는다 (길이로 강도를 확보).

resource "random_password" "redis" {
  length  = 32
  special = false
}

resource "random_password" "db" {
  length  = 32
  special = false
}

resource "random_password" "grafana_admin" {
  length  = 24
  special = false
}
