variable "name" {
  description = "자원 이름 접두사"
  type        = string
}

variable "cidr" {
  description = "네트워크 CIDR"
  type        = string
}

variable "network_offering" {
  description = "Isolated Network 오퍼링 이름"
  type        = string
}

variable "zone" {
  description = "Zone 이름"
  type        = string
}
