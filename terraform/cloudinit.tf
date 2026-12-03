# 역할별 cloud-config 렌더링 (자원 없음). 구조는 modules/cloudinit, 설정 템플릿은 ../config.

locals {
  config_dir = "${path.module}/../config"

  # 모든 VM 공통 ufw: SSH ← VPN SNAT 주소(작은 시험 확인), node_exporter ← monitoring
  ufw_common = [
    { port = 22, proto = "tcp", from = var.vpn_cidr },
    { port = local.node_exporter_port, proto = "tcp", from = local.monitoring_cidr },
  ]

  # web 슬롯 전체에서 받는 포트 (web-3을 나중에 추가해도 접속되게)
  ufw_from_web_slots = { for port in [local.app_port, local.front_port, 6379, 5432] : port => [for c in local.web_slot_cidrs : { port = port, proto = "tcp", from = c }] }

  redis_url    = "redis://:${random_password.redis.result}@${local.redis_ip}:6379/0"
  database_url = "postgresql://ticketing:${random_password.db.result}@${local.db_ip}:5432/ticketing"
}

module "cloudinit_web" {
  source = "./modules/cloudinit"
  count  = var.web_count

  role            = "web"
  ssh_public_keys = var.ssh_public_keys
  apt_mirror      = var.apt_mirror

  # 8080(HAProxy) ← 가상 라우터, 8000(앱)·8081(프론트) ← web 슬롯(HAProxy backup 경로),
  # 8000(앱 /metrics)·8405(HAProxy 지표) ← monitoring
  ufw_rules = concat(local.ufw_common,
    [{ port = local.haproxy_port, proto = "tcp", from = "${local.gateway_ip}/32" }],
    local.ufw_from_web_slots[local.app_port],
    local.ufw_from_web_slots[local.front_port],
    [
      { port = local.app_port, proto = "tcp", from = local.monitoring_cidr },
      { port = local.haproxy_stats_port, proto = "tcp", from = local.monitoring_cidr },
    ],
  )

  files = [
    {
      path        = "/etc/haproxy/haproxy.cfg"
      permissions = "0644"
      content = templatefile("${local.config_dir}/haproxy.cfg.tftpl", {
        haproxy_port     = local.haproxy_port
        stats_port       = local.haproxy_stats_port
        app_port         = local.app_port
        front_port       = local.front_port
        gateway_ip       = local.gateway_ip
        frontend_enabled = local.frontend_enabled
        self_ip          = local.web_ips[count.index]
        backup_ip        = local.web_backup_ips[count.index]
        check_inter      = var.haproxy_check_inter
      })
    },
    {
      # 앱 환경변수 (지시서 2-4 계약). docker run --env-file로 넘겨 명령줄에 비밀번호가 보이지 않게 한다
      path        = "/etc/concert/app.env"
      permissions = "0600"
      content     = <<-EOT
        APP_VERSION=${local.app_tag}
        WEB_WORKERS=${var.web_workers}
        LOCK_MODE=${var.lock_mode}
        CACHE_ENABLED=${var.cache_enabled}
        QUEUE_ENABLED=${var.queue_enabled}
        TRUSTED_PROXIES=${local.trusted_proxies}
        REDIS_URL=${local.redis_url}
        DATABASE_URL=${local.database_url}
      EOT
    },
  ]

  script_vars = {
    app_image      = var.app_image
    haproxy_image  = var.haproxy_image
    frontend_image = var.frontend_image
    app_port       = local.app_port
    front_port     = local.front_port
    haproxy_port   = local.haproxy_port
  }
}

module "cloudinit_redis" {
  source = "./modules/cloudinit"

  role            = "redis"
  ssh_public_keys = var.ssh_public_keys
  apt_mirror      = var.apt_mirror
  ufw_rules       = concat(local.ufw_common, local.ufw_from_web_slots[6379])

  files = [{
    path        = "/etc/redis/concert.conf"
    permissions = "0600"
    # CONFIG는 막지 않는다: 2B Sentinel이 페일오버 때 CONFIG REWRITE·REPLICAOF를 보낸다 (지시서 2-7)
    content = <<-EOT
      bind 127.0.0.1 ${local.redis_ip}
      protected-mode yes
      requirepass ${random_password.redis.result}
      appendonly yes
      appendfsync everysec
      rename-command FLUSHALL ""
      rename-command FLUSHDB ""
      rename-command DEBUG ""
      rename-command KEYS ""
    EOT
  }]

  script_vars = {
    apt_mirror = var.apt_mirror
    redis_ip   = local.redis_ip
  }
}

module "cloudinit_db" {
  source = "./modules/cloudinit"

  role            = "db"
  ssh_public_keys = var.ssh_public_keys
  apt_mirror      = var.apt_mirror
  ufw_rules       = concat(local.ufw_common, local.ufw_from_web_slots[5432])

  files = [
    {
      path        = "/etc/provision/pg-concert.conf"
      permissions = "0644"
      content     = <<-EOT
        listen_addresses = 'localhost,${local.db_ip}'
        password_encryption = 'scram-sha-256'
      EOT
    },
    {
      # 앱 DB·계정에 web 슬롯만 허용
      path        = "/etc/provision/pg-hba-concert.conf"
      permissions = "0644"
      content     = join("", [for c in local.web_slot_cidrs : "host ticketing ticketing ${c} scram-sha-256\n"])
    },
    {
      path        = "/etc/provision/db-init.sql"
      permissions = "0600"
      content     = <<-EOT
        CREATE ROLE ticketing LOGIN PASSWORD '${random_password.db.result}';
        CREATE DATABASE ticketing OWNER ticketing;
        REVOKE ALL ON DATABASE ticketing FROM PUBLIC;
      EOT
    },
  ]

  script_vars = {
    apt_mirror = var.apt_mirror
    db_ip      = local.db_ip
  }
}

module "cloudinit_monitoring" {
  source = "./modules/cloudinit"

  role            = "monitoring"
  ssh_public_keys = var.ssh_public_keys
  apt_mirror      = var.apt_mirror
  ufw_rules       = local.ufw_common # Prometheus·Grafana는 127.0.0.1에서만 듣고 SSH 터널로 본다

  files = [
    {
      path        = "/etc/prometheus/prometheus.yml"
      permissions = "0644"
      content = templatefile("${local.config_dir}/prometheus.yml.tftpl", {
        node_port  = local.node_exporter_port
        stats_port = local.haproxy_stats_port
        app_port   = local.app_port
        node_targets = concat(
          [for i, ip in local.web_slot_ips : { ip = ip, role = "web", name = "web-${i + 1}" }],
          [
            { ip = local.redis_ip, role = "redis", name = "redis-1" },
            { ip = local.db_ip, role = "db", name = "db-1" },
            { ip = local.monitoring_ip, role = "monitoring", name = "monitoring" },
            { ip = local.loadgen_ip, role = "loadgen", name = "loadgen" },
          ],
        )
        haproxy_targets = [for i, ip in local.web_slot_ips : { ip = ip, name = "web-${i + 1}" }]
      })
    },
    {
      path        = "/etc/grafana/provisioning/datasources/prometheus.yml"
      permissions = "0644"
      content     = file("${local.config_dir}/grafana/datasource.yml")
    },
    {
      path        = "/etc/concert/grafana.env"
      permissions = "0600"
      content     = <<-EOT
        GF_SERVER_HTTP_ADDR=127.0.0.1
        GF_SECURITY_ADMIN_USER=admin
        GF_SECURITY_ADMIN_PASSWORD=${random_password.grafana_admin.result}
        GF_ANALYTICS_REPORTING_ENABLED=false
        GF_ANALYTICS_CHECK_FOR_UPDATES=false
      EOT
    },
  ]

  script_vars = {
    prometheus_image = var.prometheus_image
    grafana_image    = var.grafana_image
  }
}

module "cloudinit_loadgen" {
  source = "./modules/cloudinit"

  role            = "loadgen"
  ssh_public_keys = var.ssh_public_keys
  apt_mirror      = var.apt_mirror
  ufw_rules       = local.ufw_common

  script_vars = {
    k6_version = var.k6_version
  }
}
