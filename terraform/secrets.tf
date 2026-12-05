# 비밀번호는 Terraform이 만든다 (지시서 2-7). output으로 내보내지 않는다. 값이 남는 곳:
#   - state(커밋 금지), CloudStack user_data
#   - user_data는 VM 안 파일(/var/lib/cloud/instance/user-data.txt)은 root만 읽지만, 메타데이터 주소(가상 라우터
#     http://<게이트웨이>/latest/user-data)로는 root가 아닌 프로세스와 앱 컨테이너도 읽는다 (2026-12-05 web 앱
#     컨테이너에서 HTTP 200 확인). 완화: metadata_block_enabled(기본 true)가 비root의 메타데이터 접근을 ufw로 거부한다
#     (modules/cloudinit/scripts/lib.sh block_metadata, S1). root는 여전히 읽는다 (근본 해결인 비밀 저장소는 범위 밖)
#   - docker inspect 환경변수 (web)
#   - 5B: Redis·Sentinel 설정 파일(root만, 페일오버 뒤 Redis CONFIG REWRITE가 redis.conf 본문에 requirepass·masterauth를
#     다시 씀), PostgreSQL .pgpass(0600, 복제·백업·exporter 사용자), exporter 환경 파일(monitoring, root만)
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
