# 2단계 작은 시험(probe) 변수. 접속 정보는 terraform.tfvars에만 (커밋 금지).
# 확인 항목: 고정 사설 IP, SSH·LB 경유 출발지(ufw 22·80 결정), user_data 변경 시 plan 동작.

variable "api_url" {
  description = "Solid Cloud(CloudStack) API 주소"
  type        = string

  validation {
    condition     = can(regex("^https://[A-Za-z0-9.-]+(:[0-9]+)?/client/api$", var.api_url))
    error_message = "api_url은 https://<호스트>/client/api 형식이어야 한다."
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

variable "ssh_public_keys" {
  description = "VM ubuntu 계정에 등록할 SSH 공개키 목록. 비밀번호 로그인은 끈다."
  type        = list(string)

  validation {
    condition     = length(var.ssh_public_keys) > 0 && alltrue([for k in var.ssh_public_keys : can(regex("^ssh-(ed25519|rsa) ", k))])
    error_message = "ssh_public_keys에는 ssh-ed25519 또는 ssh-rsa 공개키를 1개 이상 넣어야 한다."
  }
}

variable "zone" {
  description = "CloudStack Zone 이름 (대문자)"
  type        = string
  default     = "DKU"
}

variable "network_offering" {
  description = "Isolated Network 오퍼링 (1단계와 같음)"
  type        = string
  default     = "DefaultIsolatedNetworkOfferingWithSourceNatService"
}

variable "network_cidr" {
  description = "Isolated Network CIDR (본구축과 같은 대역)"
  type        = string
  default     = "192.168.0.0/24"
}

variable "template_name" {
  description = "VM 템플릿 이름 (정규식 앵커로 정확히 일치)"
  type        = string
  default     = "Ubuntu_24.04"
}

variable "offering" {
  description = "probe VM 오퍼링"
  type        = string
  default     = "Small"
}

variable "probe_ip" {
  description = "고정할 사설 IP (본구축 web-1과 같은 주소로 시험)"
  type        = string
  default     = "192.168.0.11"

  validation {
    condition     = can(regex("^192\\.168\\.0\\.([2-9]|[1-9][0-9]|1[0-9][0-9]|2[0-4][0-9]|25[0-4])$", var.probe_ip))
    error_message = "probe_ip는 192.168.0.2~254 범위여야 한다 (.1은 가상 라우터 게이트웨이로 예상)."
  }
}

variable "vpn_cidr" {
  description = "VPN SNAT 출발지 (가상 라우터 방화벽이 보는 주소)"
  type        = string
  default     = "10.0.0.10/32"
}

variable "ssh_public_port" {
  description = "SSH 포트포워딩 공용 포트 (본구축 web-1과 같음)"
  type        = number
  default     = 2201
}

variable "probe_marker" {
  description = "user_data 안 주석에만 쓰이는 표시값. 이 값만 바꿔 plan을 만들어 user_data 변경이 그 자리 수정(~)인지 교체(-/+)인지 본다 (apply하지 않음)."
  type        = string
  default     = "v1"
}
