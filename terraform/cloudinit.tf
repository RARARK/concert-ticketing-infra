# 역할별 cloud-config 렌더링 (자원 없음). 구조는 modules/cloudinit, 설정 템플릿은 ../config.

locals {
  config_dir = "${path.module}/../config"

  # 모든 VM 공통 ufw: SSH ← VPN SNAT 주소(작은 시험 확인), node_exporter ← monitoring
  ufw_common = [
    { port = 22, proto = "tcp", from = var.vpn_cidr },
    { port = local.node_exporter_port, proto = "tcp", from = local.monitoring_cidr },
  ]

  # web 슬롯 전체에서 받는 포트 (web-3을 나중에 추가해도 접속되게)
  ufw_from_web_slots = { for port in [local.app_port, local.front_port, 6379, 5432, local.sentinel_port] : port => [for c in local.web_slot_cidrs : { port = port, proto = "tcp", from = c }] }

  redis_url    = "redis://:${random_password.redis.result}@${local.redis_ip}:6379/0"
  database_url = "postgresql://ticketing:${random_password.db.result}@${local.db_ip}:5432/ticketing"

  # ---------------------------------------------------------------------------
  # Redis + Sentinel (5B 지시서 4절)
  # ---------------------------------------------------------------------------

  # 26379(Sentinel) ← web 슬롯(앱이 마스터 주소를 물음), redis 노드(Sentinel끼리. web-1은 web 슬롯에 포함)
  ufw_sentinel = local.sentinel_enabled ? concat(
    local.ufw_from_web_slots[local.sentinel_port],
    [for ip in local.redis_node_ips : { port = local.sentinel_port, proto = "tcp", from = "${ip}/32" }],
  ) : []

  # 6379 ← web 슬롯(앱·web-1 Sentinel), redis 노드(복제·Sentinel), monitoring(redis_exporter)
  ufw_redis = concat(local.ufw_common, local.ufw_from_web_slots[6379],
    [for ip in local.redis_node_ips : { port = 6379, proto = "tcp", from = "${ip}/32" }],
    [{ port = 6379, proto = "tcp", from = local.monitoring_cidr }],
    local.ufw_sentinel,
  )

  # 노드별 Redis 설정. replicaof는 여기에 넣지 않는다: Sentinel이 페일오버 때 CONFIG REWRITE로 redis.conf 본문을 고치는데,
  # include 파일에 replicaof가 있으면 재시작 때 그 값이 다시 이긴다 (provision이 redis.conf 본문에 넣는다)
  redis_conf = [for ip in local.redis_node_ips : <<-EOT
    bind 127.0.0.1 ${ip}
    protected-mode yes
    requirepass ${random_password.redis.result}
    masterauth ${random_password.redis.result}
    appendonly yes
    appendfsync everysec
    rename-command FLUSHALL ""
    rename-command FLUSHDB ""
    rename-command DEBUG ""
    rename-command KEYS ""
  EOT
  ]

  # Sentinel 설정 (redis-1·redis-2·web-1, announce-ip·bind만 다름)
  sentinel_conf = { for ip in local.sentinel_ips : ip => templatefile("${local.config_dir}/redis-sentinel.conf.tftpl", {
    self_ip           = ip
    sentinel_port     = local.sentinel_port
    sentinel_password = random_password.redis_sentinel.result
    master_name       = local.sentinel_master
    master_ip         = local.redis_ip
    quorum            = local.sentinel_quorum
    redis_password    = random_password.redis.result
    down_after_ms     = var.sentinel_down_after_ms
  }) }

  sentinel_file = { for ip in local.sentinel_ips : ip => {
    path        = "/etc/provision/sentinel.conf"
    permissions = "0600"
    content     = local.sentinel_conf[ip]
  } }

  # ---------------------------------------------------------------------------
  # PostgreSQL 복제·백업·exporter (5B 지시서 5·6·7절)
  # ---------------------------------------------------------------------------

  # 5432 ← web 슬롯(앱), db 노드(복제·백업), monitoring(postgres_exporter). db-1·db-2 같은 규칙 (승격 뒤에도 그대로).
  # 모듈에서 concat(ufw_common, web 슬롯, 이것)으로 합친다: 전체를 local 하나로 두면 Checkov 3.4.14가 edge 모듈의
  # var.vpn_cidr를 해석하지 못해 CKV_DKU_4가 FAILED가 된다 (2026-12-05 로컬 이분 탐색, 원인 미상)
  ufw_db_peers = concat(
    [for ip in local.db_node_ips : { port = 5432, proto = "tcp", from = "${ip}/32" }],
    [{ port = 5432, proto = "tcp", from = local.monitoring_cidr }],
  )

  # Debian 계열은 설정이 /etc에 있어 pg_basebackup이 복사하지 않는다 → db-1·db-2에 같은 pg_hba를 넣는다 (승격 뒤에도 그대로)
  pg_hba = join("", concat(
    [for c in local.web_slot_cidrs : "host ticketing ticketing ${c} scram-sha-256\n"],
    var.db_replica_enabled ? [for ip in local.db_node_ips : "host replication replicator ${ip}/32 scram-sha-256\n"] : [],
    var.db_replica_enabled ? [for ip in local.db_node_ips : "host ticketing backup ${ip}/32 scram-sha-256\n"] : [],
    ["host postgres exporter ${local.monitoring_cidr} scram-sha-256\n"],
  ))

  # 복제 슬롯이 WAL을 무한히 붙잡지 않게 상한 (결정 4). 넘으면 슬롯이 무효화되고 db-2를 다시 만든다
  pg_conf = { for ip in local.db_node_ips : ip => join("", [
    "listen_addresses = 'localhost,${ip}'\n",
    "password_encryption = 'scram-sha-256'\n",
    var.db_replica_enabled ? "max_slot_wal_keep_size = '1GB'\n" : "",
  ]) }

  # ---------------------------------------------------------------------------
  # 앱 환경변수 (지시서 2-4 계약 + 5B 2절 운영 값 명시 + 4-3 Sentinel)
  # ---------------------------------------------------------------------------
  app_env = join("", [for l in concat(
    [
      "APP_VERSION=${local.app_tag}",
      "WEB_WORKERS=${var.web_workers}",
      "LOCK_MODE=${var.lock_mode}",
      "CACHE_ENABLED=${var.cache_enabled}",
      "QUEUE_ENABLED=${var.queue_enabled}",
      "HOLD_TTL_SECONDS=${var.hold_ttl_seconds}",
      "QUEUE_SESSION_SECONDS=${var.queue_session_seconds}",
      "REDIS_MASTER_CHECK_SECONDS=${var.redis_master_check_seconds}",
      "TRUSTED_PROXIES=${local.trusted_proxies}",
      "REDIS_URL=${local.redis_url}",
      "DATABASE_URL=${local.database_url}",
    ],
    # Sentinel 모드: 앱이 Sentinel에 마스터 주소를 묻는다. REDIS_URL은 비밀번호·DB 번호를 읽는 용도로 남는다
    local.sentinel_enabled ? [
      "REDIS_SENTINELS=${join(",", [for ip in local.sentinel_ips : "${ip}:${local.sentinel_port}"])}",
      "REDIS_SENTINEL_MASTER=${local.sentinel_master}",
      "REDIS_SENTINEL_PASSWORD=${random_password.redis_sentinel.result}",
    ] : [],
  ) : "${l}\n"])
}

module "cloudinit_web" {
  source = "./modules/cloudinit"
  count  = var.web_count

  role            = "web"
  ssh_public_keys = var.ssh_public_keys
  apt_mirror      = var.apt_mirror
  metadata_block  = var.metadata_block_enabled

  # 8080(HAProxy) ← 가상 라우터, 8000(앱)·8081(프론트) ← web 슬롯(HAProxy backup 경로),
  # 8000(앱 /metrics)·8405(HAProxy 지표) ← monitoring, (web-1) 26379 Sentinel
  ufw_rules = concat(local.ufw_common,
    [{ port = local.haproxy_port, proto = "tcp", from = "${local.gateway_ip}/32" }],
    local.ufw_from_web_slots[local.app_port],
    local.ufw_from_web_slots[local.front_port],
    [
      { port = local.app_port, proto = "tcp", from = local.monitoring_cidr },
      { port = local.haproxy_stats_port, proto = "tcp", from = local.monitoring_cidr },
    ],
    count.index == 0 ? local.ufw_sentinel : [],
  )

  files = concat([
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
      # docker run --env-file로 넘겨 명령줄에 비밀번호가 보이지 않게 한다
      path        = "/etc/concert/app.env"
      permissions = "0600"
      content     = local.app_env
    },
    ],
    # Sentinel 3개 중 하나는 web-1 (5B 지시서 3절)
    count.index == 0 && local.sentinel_enabled ? [local.sentinel_file[local.web_ips[0]]] : [],
  )

  script_vars = {
    app_image      = var.app_image
    haproxy_image  = var.haproxy_image
    frontend_image = var.frontend_image
    app_port       = local.app_port
    front_port     = local.front_port
    haproxy_port   = local.haproxy_port
    sentinel       = count.index == 0 && local.sentinel_enabled
    sentinel_ip    = local.web_ips[count.index]
    sentinel_port  = local.sentinel_port
  }
}

# redis-1(시작 시 마스터) + redis-2(시작 시 복제본). 페일오버 뒤 역할은 Sentinel이 바꾼다
module "cloudinit_redis" {
  source = "./modules/cloudinit"
  count  = length(local.redis_node_ips)

  role            = "redis"
  ssh_public_keys = var.ssh_public_keys
  apt_mirror      = var.apt_mirror
  metadata_block  = var.metadata_block_enabled
  ufw_rules       = local.ufw_redis

  files = concat([{
    path        = "/etc/redis/concert.conf"
    permissions = "0600"
    # CONFIG·REPLICAOF는 막지 않는다: Sentinel이 페일오버 때 CONFIG REWRITE·REPLICAOF를 보낸다 (지시서 2-7, 5B 4-1)
    content = local.redis_conf[count.index]
    }],
    local.sentinel_enabled ? [local.sentinel_file[local.redis_node_ips[count.index]]] : [],
  )

  script_vars = {
    apt_mirror    = var.apt_mirror
    redis_ip      = local.redis_node_ips[count.index]
    master_ip     = count.index == 0 ? "" : local.redis_ip
    sentinel      = local.sentinel_enabled
    sentinel_port = local.sentinel_port
  }
}

module "cloudinit_db" {
  source = "./modules/cloudinit"

  role            = "db"
  ssh_public_keys = var.ssh_public_keys
  apt_mirror      = var.apt_mirror
  metadata_block  = var.metadata_block_enabled
  ufw_rules       = concat(local.ufw_common, local.ufw_from_web_slots[5432], local.ufw_db_peers)

  files = [
    {
      path        = "/etc/provision/pg-concert.conf"
      permissions = "0644"
      content     = local.pg_conf[local.db_ip]
    },
    {
      path        = "/etc/provision/pg-hba-concert.conf"
      permissions = "0644"
      content     = local.pg_hba
    },
    {
      # 역할: ticketing(앱), exporter(pg_monitor), (5B) replicator(복제), backup(pg_read_all_data, 백업 전용 읽기)
      path        = "/etc/provision/db-init.sql"
      permissions = "0600"
      content = join("", [for l in concat(
        [
          "CREATE ROLE ticketing LOGIN PASSWORD '${random_password.db.result}';",
          "CREATE DATABASE ticketing OWNER ticketing;",
          "REVOKE ALL ON DATABASE ticketing FROM PUBLIC;",
          "CREATE ROLE exporter LOGIN CONNECTION LIMIT 3 PASSWORD '${random_password.db_exporter.result}';",
          "GRANT pg_monitor TO exporter;",
        ],
        var.db_replica_enabled ? [
          "CREATE ROLE replicator LOGIN REPLICATION CONNECTION LIMIT 5 PASSWORD '${random_password.db_replication.result}';",
          "CREATE ROLE backup LOGIN CONNECTION LIMIT 3 PASSWORD '${random_password.db_backup.result}';",
          "GRANT pg_read_all_data TO backup;",
          "GRANT CONNECT ON DATABASE ticketing TO backup;",
          "SELECT pg_create_physical_replication_slot('${local.db_replica_slot}');",
        ] : [],
      ) : "${l}\n"])
    },
  ]

  script_vars = {
    apt_mirror = var.apt_mirror
    db_ip      = local.db_ip
  }
}

# db-2: db-1이 준비되면 pg_basebackup -R로 복제본을 만들고, 10분 백업 cron을 둔다 (5B 지시서 5·6절)
module "cloudinit_db_replica" {
  source = "./modules/cloudinit"
  count  = var.db_replica_enabled ? 1 : 0

  role            = "db_replica"
  ssh_public_keys = var.ssh_public_keys
  apt_mirror      = var.apt_mirror
  metadata_block  = var.metadata_block_enabled
  ufw_rules       = concat(local.ufw_common, local.ufw_from_web_slots[5432], local.ufw_db_peers)

  files = [
    {
      path        = "/etc/provision/pg-concert.conf"
      permissions = "0644"
      content     = local.pg_conf[local.db_replica_ip]
    },
    {
      path        = "/etc/provision/pg-hba-concert.conf"
      permissions = "0644"
      content     = local.pg_hba
    },
    {
      # postgres 사용자의 .pgpass로 설치한다 (pg_basebackup·백업이 명령줄에 비밀번호를 쓰지 않게)
      path        = "/etc/provision/pgpass"
      permissions = "0600"
      content     = <<-EOT
        ${local.db_ip}:5432:replication:replicator:${random_password.db_replication.result}
        ${local.db_replica_ip}:5432:replication:replicator:${random_password.db_replication.result}
        *:5432:ticketing:backup:${random_password.db_backup.result}
      EOT
    },
    {
      path        = "/usr/local/sbin/pg-backup.sh"
      permissions = "0755"
      content = templatefile("${local.config_dir}/pg-backup.sh.tftpl", {
        hosts = join(",", local.db_node_ips)
        ports = join(",", [for _ in local.db_node_ips : "5432"])
      })
    },
    {
      path        = "/etc/provision/concert-backup.cron"
      permissions = "0644"
      content     = "*/10 * * * * postgres /usr/local/sbin/pg-backup.sh > /dev/null 2>&1\n"
    },
  ]

  script_vars = {
    apt_mirror = var.apt_mirror
    db_ip      = local.db_replica_ip
    primary_ip = local.db_ip
    slot       = local.db_replica_slot
  }
}

module "cloudinit_monitoring" {
  source = "./modules/cloudinit"

  role            = "monitoring"
  ssh_public_keys = var.ssh_public_keys
  apt_mirror      = var.apt_mirror
  metadata_block  = var.metadata_block_enabled
  ufw_rules       = local.ufw_common # Prometheus·Grafana·exporter는 127.0.0.1에서만 듣고 SSH 터널로 본다

  files = concat(
    [
      {
        path        = "/etc/prometheus/prometheus.yml"
        permissions = "0644"
        content = templatefile("${local.config_dir}/prometheus.yml.tftpl", {
          node_port  = local.node_exporter_port
          stats_port = local.haproxy_stats_port
          app_port   = local.app_port
          node_targets = concat(
            [for i, ip in local.web_slot_ips : { ip = ip, role = "web", name = "web-${i + 1}" }],
            [for i, ip in local.redis_node_ips : { ip = ip, role = "redis", name = "redis-${i + 1}" }],
            [for i, ip in local.db_node_ips : { ip = ip, role = "db", name = "db-${i + 1}" }],
            [
              { ip = local.monitoring_ip, role = "monitoring", name = "monitoring" },
              { ip = local.loadgen_ip, role = "loadgen", name = "loadgen" },
            ],
          )
          haproxy_targets = [for i, ip in local.web_slot_ips : { ip = ip, name = "web-${i + 1}" }]
          redis_exporters = local.redis_exporters
          pg_exporters    = local.pg_exporters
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
    ],
    # exporter 접속 정보 (대상별 1개, docker run --env-file). redis_exporter는 Redis 기본 사용자 비밀번호를 쓴다 (5B 12절 한계)
    [for e in local.redis_exporters : {
      path        = "/etc/concert/exporter-${e.name}.env"
      permissions = "0600"
      content     = "REDIS_ADDR=redis://${e.ip}:6379\nREDIS_PASSWORD=${random_password.redis.result}\n"
    }],
    [for e in local.pg_exporters : {
      path        = "/etc/concert/exporter-${e.name}.env"
      permissions = "0600"
      content     = "DATA_SOURCE_NAME=postgresql://exporter:${random_password.db_exporter.result}@${e.ip}:5432/postgres?sslmode=require\n"
    }],
  )

  script_vars = {
    prometheus_image = var.prometheus_image
    grafana_image    = var.grafana_image
    exporters = concat(
      [for e in local.redis_exporters : { name = e.name, port = e.port, image = var.redis_exporter_image }],
      [for e in local.pg_exporters : { name = e.name, port = e.port, image = var.postgres_exporter_image }],
    )
  }
}

module "cloudinit_loadgen" {
  source = "./modules/cloudinit"

  role            = "loadgen"
  ssh_public_keys = var.ssh_public_keys
  apt_mirror      = var.apt_mirror
  metadata_block  = var.metadata_block_enabled
  ufw_rules       = local.ufw_common

  script_vars = {
    k6_version = var.k6_version
  }
}
