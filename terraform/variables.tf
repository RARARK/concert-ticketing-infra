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
}

variable "zone" {
  description = "CloudStack Zone 이름"
  type        = string
  default     = "DKU"
}

variable "vpn_cidr" {
  description = "SSH·관리 포트를 허용할 출발지. VPN 클라이언트(10.8.0.x)는 OpenVPN 서버에서 10.0.0.10으로 SNAT되어 방화벽에는 이 주소로 보인다."
  type        = string
  default     = "10.0.0.10/32"
}
