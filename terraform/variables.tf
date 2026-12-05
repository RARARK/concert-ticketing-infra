# ---------------------------------------------------------------------------
# 접속 정보 (terraform.tfvars에만 기재, 커밋 금지)
# ---------------------------------------------------------------------------

variable "api_url" {
  description = "Solid Cloud(CloudStack) API 주소. 9주차 실습 provider 설정의 값을 사용한다."
  type        = string

  # 형식이 틀리면 provider가 요청 URL(apiKey 포함)을 오류에 출력하므로, API 호출 전에 막는다.
  validation {
    condition     = can(regex("^https://[A-Za-z0-9.-]+(:[0-9]+)?/client/api$", var.api_url))
    error_message = "api_url은 https://<호스트>/client/api 형식이어야 한다 (https://나 /client/api가 중복되지 않게)."
  }
}

variable "api_key" {
  description = "CloudStack API 키 (terraform.tfvars에만 기재, 커밋 금지)"
  type        = string
  sensitive   = true
}

variable "secret_key" {
  description = "CloudStack 시크릿 키 (terraform.tfvars에만 기재, 커밋 금지)"
  type        = string
  sensitive   = true
}

variable "name_prefix" {
  description = "자원 이름 접두사 (예: 학번)"
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9-]{1,20}$", var.name_prefix))
    error_message = "name_prefix는 소문자·숫자·하이픈 1~20자여야 한다 (VM 호스트 이름에 들어감)."
  }
}

# ---------------------------------------------------------------------------
# 환경값 (1단계에서 listZones·listNetworkOfferings·listServiceOfferings로 확인)
# ---------------------------------------------------------------------------

variable "zone" {
  description = "CloudStack Zone 이름 (대문자)"
  type        = string
  default     = "DKU"
}

variable "network_offering" {
  description = "Isolated Network 오퍼링. SourceNat·Firewall·PortForwarding·Lb를 VirtualRouter가 제공한다."
  type        = string
  default     = "DefaultIsolatedNetworkOfferingWithSourceNatService"
}

variable "network_cidr" {
  description = "Isolated Network CIDR. VM 사설 IP는 이 대역의 고정 호스트 번호(locals.tf)로 정한다."
  type        = string
  default     = "192.168.0.0/24"

  validation {
    condition     = can(cidrhost(var.network_cidr, 0)) && tonumber(split("/", var.network_cidr)[1]) <= 25
    error_message = "network_cidr는 /25보다 넓은 CIDR이어야 한다 (호스트 번호 .51까지 사용)."
  }
}

variable "template_name" {
  description = "VM 템플릿 이름 (featured). 정규식 앵커(^…$)를 붙여 정확히 이 이름만 고른다."
  type        = string
  default     = "Ubuntu_24.04"
}

variable "small_offering" {
  description = "web·redis·db·monitoring 컴퓨트 오퍼링 (Small = 1 vCPU / 2 GiB)"
  type        = string
  default     = "Small"
}

variable "medium_offering" {
  description = "loadgen 컴퓨트 오퍼링 (Medium = 2 vCPU / 4 GiB)"
  type        = string
  default     = "Medium"
}

variable "root_disk_size" {
  description = "루트 디스크 크기 (GB)"
  type        = number
  default     = 20
}

# ---------------------------------------------------------------------------
# 접근 제어
# ---------------------------------------------------------------------------

variable "vpn_cidr" {
  description = "SSH·LB를 허용할 출발지. VPN 클라이언트(10.8.0.x)는 OpenVPN 서버에서 10.0.0.10으로 SNAT되어 방화벽·VM에는 이 주소로 보인다 (2026-12-03 작은 시험 확인)."
  type        = string
  default     = "10.0.0.10/32"

  validation {
    condition     = can(cidrhost(var.vpn_cidr, 0))
    error_message = "vpn_cidr는 CIDR 형식이어야 한다."
  }
}

variable "ssh_public_keys" {
  description = "VM ubuntu 계정에 등록할 SSH 공개키 목록 (Windows·WSL 각각의 id_ed25519.pub). 비밀번호 로그인은 끈다."
  type        = list(string)

  validation {
    condition     = length(var.ssh_public_keys) > 0 && alltrue([for k in var.ssh_public_keys : can(regex("^ssh-(ed25519|rsa) ", k))])
    error_message = "ssh_public_keys에는 ssh-ed25519 또는 ssh-rsa 공개키를 1개 이상 넣어야 한다."
  }
}

# ---------------------------------------------------------------------------
# 구성
# ---------------------------------------------------------------------------

variable "web_count" {
  description = "web VM 대수. 기본 2, S2 확장 실험 때 3. 허용 주소(ufw·pg_hba)와 Prometheus 대상은 예약 슬롯 4개 기준이라 대수를 바꿔도 다른 VM은 바뀌지 않는다."
  type        = number
  default     = 2

  validation {
    condition     = var.web_count >= 1 && var.web_count <= 4
    error_message = "web_count는 1~4여야 한다 (예약 슬롯 .11~.14, SSH 포트 2201~2204)."
  }
}

variable "apt_mirror" {
  description = "apt 기본 미러 (cloud-init apt.primary). 보안 업데이트 소스는 바꾸지 않는다. 1단계 1회 비교: 카카오 65~67 MB/s, 기본 미러 0.27~8 MB/s."
  type        = string
  default     = "http://mirror.kakao.com/ubuntu/"

  validation {
    condition     = can(regex("^https?://[A-Za-z0-9.-]+(:[0-9]+)?/[A-Za-z0-9._/-]*/$", var.apt_mirror))
    error_message = "apt_mirror는 http(s)://<호스트>/<경로>/ 형식이어야 한다 (끝에 /)."
  }
}

# ---------------------------------------------------------------------------
# 이미지·버전 (latest 금지)
# ---------------------------------------------------------------------------

variable "app_image" {
  description = "앱 이미지. 값은 커밋되는 app-image.auto.tfvars에 둔다 (deploy-web.sh가 배포 성공 후 갱신). web은 user_data 변경을 무시하므로 새로 만들어지는 web에만 적용된다."
  type        = string

  validation {
    condition     = can(regex("^ghcr\\.io/[a-z0-9_.-]+/[a-z0-9_.-]+:[A-Za-z0-9_.-]+$", var.app_image)) && !endswith(var.app_image, ":latest")
    error_message = "app_image는 ghcr.io/<소문자 owner>/<이름>:<태그> 형식이어야 하고 latest는 쓰지 않는다."
  }
}

variable "frontend_image" {
  description = "프론트 이미지 (3단계). 비우면 프론트 컨테이너를 띄우지 않고 HAProxy가 모든 경로를 앱으로 보낸다 (2A 자리표시자 측정용). 넣으면 /api/*·/healthz → 앱, 그 외 → 프론트. web은 user_data 변경을 무시하므로 켜고 끌 때는 -replace로 한 대씩 다시 만든다"
  type        = string
  default     = ""

  validation {
    condition     = var.frontend_image == "" || (can(regex("^ghcr\\.io/[a-z0-9_.-]+/[a-z0-9_.-]+:[A-Za-z0-9_.-]+$", var.frontend_image)) && !endswith(var.frontend_image, ":latest"))
    error_message = "frontend_image는 비우거나 ghcr.io/<소문자 owner>/<이름>:<태그> 형식이어야 하고 latest는 쓰지 않는다."
  }
}

variable "lock_mode" {
  description = "앱 LOCK_MODE (none | redis). web은 user_data 변경을 무시하므로 실행 중인 web의 값은 deploy-web.sh로 바꾼다. 4단계 '개선 전' 측정은 none"
  type        = string
  default     = "redis"

  validation {
    condition     = contains(["none", "redis"], var.lock_mode)
    error_message = "lock_mode는 none 또는 redis여야 한다."
  }
}

variable "cache_enabled" {
  description = "앱 CACHE_ENABLED. 실행 중인 web의 값은 deploy-web.sh로 바꾼다. 4단계 '개선 전' 측정은 false"
  type        = bool
  default     = true
}

variable "queue_enabled" {
  description = "앱 QUEUE_ENABLED. 5B부터 운영 기본값 true (재구축 직후 flags 없이 운영 상태, 5B 지시서 2절). 실행 중인 web은 deploy-web.sh flags로 바꾼다"
  type        = bool
  default     = true
}

variable "hold_ttl_seconds" {
  description = "앱 HOLD_TTL_SECONDS (좌석 선점 유지 시간). 앱 기본값과 같지만 app.env에 명시해 deploy-web.sh check에서 보이게 한다 (5B 지시서 2절). 측정용 값은 flags로만 바꾼다"
  type        = number
  default     = 300

  validation {
    condition     = var.hold_ttl_seconds >= 1 && var.hold_ttl_seconds <= 999 && floor(var.hold_ttl_seconds) == var.hold_ttl_seconds
    error_message = "hold_ttl_seconds는 1~999 정수여야 한다 (deploy-web.sh flags와 같은 범위)."
  }
}

variable "redis_master_check_seconds" {
  description = "앱 REDIS_MASTER_CHECK_SECONDS (6단계 C안: worker마다 N초마다 Sentinel에 마스터 주소를 묻고 바뀌면 풀을 옮김, 0 = 끔). 2026-12-06 S1 R4(계획된 전환)에서 선점 손실 55 → 6건이라 운영 기본값 1. 실행 중인 web은 deploy-web.sh flags로 바꾼다"
  type        = number
  default     = 1

  validation {
    condition     = var.redis_master_check_seconds >= 0 && var.redis_master_check_seconds <= 60 && floor(var.redis_master_check_seconds) == var.redis_master_check_seconds
    error_message = "redis_master_check_seconds는 0~60 정수여야 한다 (deploy-web.sh flags와 같은 범위, 0 = 끔)."
  }
}

variable "queue_session_seconds" {
  description = "앱 QUEUE_SESSION_SECONDS (입장 후 세션 유지 시간). app.env에 명시 (5B 지시서 2절)"
  type        = number
  default     = 600

  validation {
    condition     = var.queue_session_seconds >= 1 && var.queue_session_seconds <= 9999 && floor(var.queue_session_seconds) == var.queue_session_seconds
    error_message = "queue_session_seconds는 1~9999 정수여야 한다 (deploy-web.sh flags와 같은 범위)."
  }
}

variable "web_workers" {
  description = "앱 gunicorn worker 수 (Small 1 vCPU 기준 2부터 시작)"
  type        = number
  default     = 2
}

variable "haproxy_image" {
  description = "HAProxy 공식 이미지 (3.4 LTS). Prometheus exporter 포함 확인(2026-12-03, haproxy -vv: USE_PROMEX=1)"
  type        = string
  default     = "haproxy:3.4.9"
}

variable "haproxy_check_inter" {
  description = "HAProxy 헬스체크 주기(be_app·be_front의 inter, fall 2 rise 2는 고정). 2026-12-05 S1 결과로 2s → 1s (앱 멈춤 실패 1.1~1.4% → 0.8%, 감지 4.1~5.1초 → 3.4초, CPU 포화 부하에서도 오탐 0). web은 user_data 변경을 무시하므로 바꾸면 web을 한 대씩 -replace 해야 적용된다"
  type        = string
  default     = "1s"

  validation {
    condition     = contains(["500ms", "1s", "2s", "3s"], var.haproxy_check_inter)
    error_message = "haproxy_check_inter는 500ms, 1s, 2s, 3s 중 하나여야 합니다."
  }
}

variable "prometheus_image" {
  description = "Prometheus 이미지"
  type        = string
  default     = "prom/prometheus:v3.16.0"
}

variable "grafana_image" {
  description = "Grafana 이미지"
  type        = string
  default     = "grafana/grafana:13.3.2"
}

variable "k6_version" {
  description = "loadgen에 설치할 k6 버전 (GitHub 릴리스 태그, 체크섬 검증)"
  type        = string
  default     = "v2.4.0"
}

variable "metadata_block_enabled" {
  description = "모든 VM에서 root가 아닌 프로세스(앱 컨테이너 포함)의 가상 라우터 메타데이터(80, user_data에 비밀번호)·비밀번호 서버(8080) 접속을 ufw owner match로 거부한다 (S1 user_data 노출 완화). root(cloud-init)는 그대로 읽는다. false면 이전과 같음"
  type        = bool
  default     = true
}

variable "redis_replica_enabled" {
  description = "redis-2(복제본) + Sentinel 3개(redis-1·redis-2·web-1)와 앱 Sentinel 모드 (5B). false면 2A 구성(redis-1 단독, 앱 REDIS_URL 직접 연결)"
  type        = bool
  default     = true
}

variable "db_replica_enabled" {
  description = "db-2(스트리밍 복제본, 복제 슬롯) + db-2의 10분 백업 cron (5B). false면 db-1 단독"
  type        = bool
  default     = true
}

variable "sentinel_down_after_ms" {
  description = "Sentinel down-after-milliseconds (5B 결정 2: 5000). 6~7단계 비교용. Sentinel은 cloud-init에서만 설정하므로 바꾸면 redis·web-1을 다시 만들어야 적용된다"
  type        = number
  default     = 5000

  validation {
    condition     = var.sentinel_down_after_ms >= 1000 && var.sentinel_down_after_ms <= 60000
    error_message = "sentinel_down_after_ms는 1000~60000이어야 한다."
  }
}

variable "redis_exporter_image" {
  description = "Redis 지표 exporter (monitoring VM 컨테이너, 5B 결정 7). 2026-12-05 로컬 확인: 비루트 UID 59000, REDIS_ADDR·REDIS_PASSWORD 환경변수"
  type        = string
  default     = "oliver006/redis_exporter:v1.99.0"
}

variable "postgres_exporter_image" {
  description = "PostgreSQL 지표 exporter (monitoring VM 컨테이너, 5B 결정 7). 2026-12-05 로컬 확인: 사용자 nobody, DATA_SOURCE_NAME 환경변수, replication·stat_replication collector 기본 켬"
  type        = string
  default     = "prometheuscommunity/postgres-exporter:v0.21.1"
}

variable "lb_algorithm" {
  description = "가상 라우터 LB 알고리즘 (roundrobin·leastconn·source). RR vs Least-Conn 실험 때 이 값을 바꾼다"
  type        = string
  default     = "roundrobin"
}
