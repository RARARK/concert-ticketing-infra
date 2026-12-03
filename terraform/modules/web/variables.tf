variable "name" {
  description = "VM 이름 접두사 (뒤에 -1, -2 …)"
  type        = string
}

variable "ip_addresses" {
  description = "web VM 고정 사설 IP 목록 (개수 = web 대수)"
  type        = list(string)
}

variable "user_data" {
  description = "web VM별 cloud-config (ip_addresses와 같은 순서·개수, 비밀번호 포함)"
  type        = list(string)
  sensitive   = true
}

variable "service_offering_id" {
  description = "컴퓨트 오퍼링 ID"
  type        = string
}

variable "network_id" {
  description = "네트워크 ID"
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
