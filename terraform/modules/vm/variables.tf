variable "name" {
  description = "VM 이름 (호스트 이름)"
  type        = string
}

variable "service_offering_id" {
  description = "컴퓨트 오퍼링 ID"
  type        = string
}

variable "network_id" {
  description = "네트워크 ID"
  type        = string
}

variable "ip_address" {
  description = "고정 사설 IP"
  type        = string
}

variable "template_id" {
  description = "템플릿 ID"
  type        = string
}

variable "zone" {
  description = "Zone 이름"
  type        = string
}

variable "root_disk_size" {
  description = "루트 디스크 크기 (GB)"
  type        = number
}

variable "user_data" {
  description = "cloud-config (비밀번호 포함 가능)"
  type        = string
  sensitive   = true
}
