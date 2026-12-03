# 사설 IP·포트는 여기 한 곳에서 정한다 (지시서 2-1). 모든 모듈은 여기서 값을 받는다.
# 설정 파일(앱의 Redis·DB 주소, Prometheus 대상)이 서로의 IP를 알아야 하므로 IP를 고정한다
# (출력값으로 받으면 순환 참조가 생긴다). 고정 IP 동작은 2026-12-03 작은 시험에서 확인.
locals {
  # 가상 라우터(게이트웨이). LB를 거친 요청은 VM에 이 주소로 보인다 (작은 시험 확인)
  gateway_ip = cidrhost(var.network_cidr, 1)

  # web 예약 슬롯: 허용 주소(ufw·pg_hba)와 Prometheus 대상은 실제 대수가 아니라 슬롯 기준이다.
  # cloud-init은 처음 한 번만 실행되므로, web-3을 나중에 추가해도 redis·db·기존 web·monitoring을
  # 다시 만들지 않고 접속되게 하기 위해서다 (4단계 계획 B, 2026-12-04 사용자 승인).
  web_slots       = 4
  web_slot_ips    = [for i in range(local.web_slots) : cidrhost(var.network_cidr, 11 + i)]
  web_ips         = slice(local.web_slot_ips, 0, var.web_count)
  web_slot_cidrs  = [for ip in local.web_slot_ips : "${ip}/32"]
  web_ssh_ports   = [for i in range(var.web_count) : 2201 + i]
  web_backup_ips  = [for i in range(var.web_count) : i == 0 ? local.web_slot_ips[1] : local.web_slot_ips[0]]
  redis_ip        = cidrhost(var.network_cidr, 21)
  db_ip           = cidrhost(var.network_cidr, 31)
  monitoring_ip   = cidrhost(var.network_cidr, 41)
  loadgen_ip      = cidrhost(var.network_cidr, 51)
  monitoring_cidr = "${local.monitoring_ip}/32"

  # 2B 예약 (지금은 만들지 않는다): redis-2 .22 (2212), db-2 .32 (2222)
  redis_replica_ip = cidrhost(var.network_cidr, 22)
  db_replica_ip    = cidrhost(var.network_cidr, 32)

  ssh_port = {
    redis      = 2211
    db         = 2221
    monitoring = 2231
    loadgen    = 2241
  }

  # 포트
  app_port           = 8000
  front_port         = 8081 # 프론트(nginx-unprivileged). HAProxy가 8080을 쓰므로 (3단계 D1)
  haproxy_port       = 8080 # HAProxy 이미지가 비루트(uid 99)라 host 네트워크에서 1024 미만을 못 연다 → LB 80 → 8080
  haproxy_stats_port = 8405
  node_exporter_port = 9100

  app_tag = split(":", var.app_image)[1]

  frontend_enabled = var.frontend_image != ""

  # 앱이 X-Forwarded-For를 믿을 직접 연결 상대: 로컬 HAProxy, 가상 라우터, 다른 web의 HAProxy(backup 경로).
  # 형식: 쉼표로 구분한 CIDR (3단계 앱과 합의할 형식)
  trusted_proxies = join(",", concat(["127.0.0.1/32", "${local.gateway_ip}/32"], local.web_slot_cidrs))
}
