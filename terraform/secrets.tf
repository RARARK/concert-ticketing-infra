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

# 5B (지시서 4·5·6·7절). 앱·복제·Sentinel·백업·exporter가 서로 다른 비밀번호를 쓰게 나눈다
# (한 곳에서 새어도 다른 권한까지 가지 않게. redis_exporter는 예외: Redis 기본 사용자 비밀번호를 쓴다, 지시서 12절 한계).

resource "random_password" "redis_sentinel" {
  length  = 32
  special = false
}

resource "random_password" "db_replication" {
  length  = 32
  special = false
}

resource "random_password" "db_backup" {
  length  = 32
  special = false
}

resource "random_password" "db_exporter" {
  length  = 32
  special = false
}
