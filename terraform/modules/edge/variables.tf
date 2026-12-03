variable "name" {
  description = "자원 이름 접두사"
  type        = string
}

variable "network_id" {
  description = "네트워크 ID"
  type        = string
}

variable "network_cidr" {
  description = "네트워크 CIDR (egress 출발지, LB Hairpin 허용)"
  type        = string
}

variable "vpn_cidr" {
  description = "SSH·HTTP를 허용할 VPN SNAT 주소"
  type        = string
}

variable "ssh_forwards" {
  description = "SSH 포트포워딩 목록 (공용 포트 → VM 22)"
  type = list(object({
    public_port = number
    vm_id       = string
  }))

  validation {
    condition     = length(var.ssh_forwards) > 0 && alltrue([for f in var.ssh_forwards : f.public_port >= 2201 && f.public_port <= 2250])
    error_message = "SSH 공용 포트는 2201~2250 범위여야 한다 (CKV_DKU_4 검사 범위)."
  }
}

variable "web_ids" {
  description = "LB 멤버 (web VM ID 목록)"
  type        = list(string)
}

variable "lb_private_port" {
  description = "LB가 보내는 web 포트 (HAProxy)"
  type        = number
}

variable "lb_algorithm" {
  description = "가상 라우터 LB 알고리즘 (roundrobin·leastconn·source). RR vs Least-Conn 실험 때 바꾼다"
  type        = string
  default     = "roundrobin"

  validation {
    condition     = contains(["roundrobin", "leastconn", "source"], var.lb_algorithm)
    error_message = "lb_algorithm은 roundrobin·leastconn·source 중 하나여야 한다."
  }
}
