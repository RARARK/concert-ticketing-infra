# ---------------------------------------------------------------------------
# 접속 정보 (terraform.tfvars에만 기재, 커밋 금지)
# ---------------------------------------------------------------------------

variable "api_url" {
  description = "Solid Cloud(CloudStack) API 주소. ~/w9-iac/variables.tf 의 api_url 기본값을 그대로 사용한다."
  type        = string

  # 형식이 틀리면 provider가 요청 URL(apiKey 포함)을 오류에 출력하므로, API 호출 전에 막는다.
  validation {
    condition     = can(regex("^https://[A-Za-z0-9.-]+(:[0-9]+)?/client/api$", var.api_url))
    error_message = "api_url은 https://<호스트>/client/api 형식이어야 한다 (https://나 /client/api가 중복되지 않게)."
  }
}

variable "api_key" {
  description = "CloudStack API 키"
  type        = string
  sensitive   = true
}

variable "secret_key" {
  description = "CloudStack 시크릿 키"
  type        = string
  sensitive   = true
}

variable "name_prefix" {
  description = "자원 이름 접두사 (학번)"
  type        = string
}

# ---------------------------------------------------------------------------
# 환경값 (2026-12-01 listZones·listNetworkOfferings·listServiceOfferings로 확인)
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
  description = "Isolated Network CIDR"
  type        = string
  default     = "192.168.0.0/24"

  validation {
    condition     = can(cidrhost(var.network_cidr, 0))
    error_message = "network_cidr는 CIDR 형식이어야 한다."
  }
}

variable "template_name" {
  description = "VM 템플릿 이름 (featured). 정규식 앵커(^…$)를 붙여 정확히 이 이름만 고른다."
  type        = string
  default     = "Ubuntu_24.04"
}

variable "web_offering" {
  description = "web VM 컴퓨트 오퍼링 (Small = 1 vCPU / 2 GiB)"
  type        = string
  default     = "Small"
}

variable "loadgen_offering" {
  description = "loadgen VM 컴퓨트 오퍼링 (Medium = 2 vCPU / 4 GiB)"
  type        = string
  default     = "Medium"
}

variable "root_disk_size" {
  description = "루트 디스크 크기 (GB)"
  type        = number
  default     = 20
}

variable "web_count" {
  description = "web VM 대수. Spike는 2대 (확장 실험 시 3)"
  type        = number
  default     = 2

  validation {
    condition     = var.web_count >= 1 && var.web_count <= 8
    error_message = "web_count는 1~8 사이여야 한다 (SSH 포트 2201~2208 사용)."
  }
}

# ---------------------------------------------------------------------------
# 접근 제어
# ---------------------------------------------------------------------------

variable "vpn_cidr" {
  description = "SSH를 허용할 출발지. VPN 클라이언트는 10.8.0.x를 받지만 OpenVPN 서버에서 10.0.0.10으로 SNAT되어 방화벽에는 이 주소로 보인다 (수업 공지, 2026-12-01 실측 확인)."
  type        = string
  default     = "10.0.0.10/32"

  validation {
    condition     = can(cidrhost(var.vpn_cidr, 0))
    error_message = "vpn_cidr는 CIDR 형식이어야 한다."
  }
}

variable "http_allowed_cidrs" {
  description = "LB(HTTP 80)를 허용할 출발지 대역 목록. 비우면 [vpn_cidr, network_cidr] (loadgen의 Hairpin 시험용)."
  type        = list(string)
  default     = []
}

variable "ssh_public_keys" {
  description = "VM ubuntu 계정에 등록할 SSH 공개키 목록 (Windows·WSL 각각의 id_ed25519.pub). 비밀번호 로그인은 끈다."
  type        = list(string)

  validation {
    condition     = length(var.ssh_public_keys) > 0 && alltrue([for k in var.ssh_public_keys : can(regex("^ssh-(ed25519|rsa) ", k))])
    error_message = "ssh_public_keys에는 ssh-ed25519 또는 ssh-rsa 공개키를 1개 이상 넣어야 한다."
  }
}

variable "ssh_port_base" {
  description = "SSH 포트포워딩 공인 포트 시작값. web-N은 base+N, loadgen은 base+10"
  type        = number
  default     = 2200
}

# ---------------------------------------------------------------------------
# 애플리케이션
# ---------------------------------------------------------------------------

variable "app_version" {
  description = "Spike 앱 버전 (컨테이너 이미지 태그, GET / 응답에 표시)"
  type        = string
  default     = "spike-0.2.0" # 0.2.0: 기본 이미지 trixie로 변경
}

variable "web_workers" {
  description = "gunicorn worker 수 (Small 1 vCPU 기준 2부터 시작)"
  type        = number
  default     = 2
}

variable "k6_version" {
  description = "loadgen에 설치할 k6 버전 (GitHub 릴리스 태그, 체크섬 검증)"
  type        = string
  default     = "v2.4.0"
}
