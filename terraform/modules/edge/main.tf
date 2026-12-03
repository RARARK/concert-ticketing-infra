# 공용 IP 2개(SSH용·LB용), 가상 라우터 방화벽, SSH 포트포워딩, LB 규칙, egress.
# 모두 VM 생성(= 네트워크 Implemented, 가상 라우터 생성) 뒤에 만들어야 한다 (1단계 1차 apply 530 오류).
# 루트에서 이 모듈에 depends_on으로 VM 모듈들을 건다.

resource "cloudstack_ipaddress" "ssh" {
  network_id = var.network_id
}

resource "cloudstack_ipaddress" "lb" {
  network_id = var.network_id
}

locals {
  ssh_ports     = [for f in var.ssh_forwards : f.public_port]
  ssh_port_span = "${min(local.ssh_ports...)}-${max(local.ssh_ports...)}"
}

# SSH 포트포워딩 (ssh IP): 공용 포트 → 각 VM 22. 포트포워딩은 출발지를 바꾸지 않는다 (VM에는 10.0.0.10)
resource "cloudstack_port_forward" "ssh" {
  ip_address_id = cloudstack_ipaddress.ssh.id

  dynamic "forward" {
    for_each = var.ssh_forwards

    content {
      protocol           = "tcp"
      private_port       = 22
      public_port        = forward.value.public_port
      virtual_machine_id = forward.value.vm_id
    }
  }
}

# Ingress: SSH 포트 범위 ← VPN SNAT 주소만 (CKV_DKU_4)
resource "cloudstack_firewall" "ssh" {
  ip_address_id = cloudstack_ipaddress.ssh.id

  rule {
    cidr_list = [var.vpn_cidr]
    protocol  = "tcp"
    ports     = [local.ssh_port_span]
  }
}

# Ingress: HTTP 80 (lb IP) ← VPN + 네트워크 내부(loadgen Hairpin)
resource "cloudstack_firewall" "http" {
  ip_address_id = cloudstack_ipaddress.lb.id

  rule {
    cidr_list = [var.vpn_cidr, var.network_cidr]
    protocol  = "tcp"
    ports     = ["80"]
  }
}

# 가상 라우터 LB: 공용 80 → web HAProxy(lb_private_port), 라운드로빈.
# provider 0.5.0의 이 리소스에는 헬스체크 속성이 없다. 연결 수준 장애만 제외된다 (1단계 실측) → 앱 정지는 HAProxy가 처리
resource "cloudstack_loadbalancer_rule" "http" {
  name          = "${var.name}-http"
  description   = "concert-ticketing web LB (HAProxy)"
  ip_address_id = cloudstack_ipaddress.lb.id
  network_id    = var.network_id
  algorithm     = var.lb_algorithm
  protocol      = "tcp"
  public_port   = 80
  private_port  = var.lb_private_port
  member_ids    = var.web_ids
}

# Egress: 오퍼링 기본 정책이 차단이라 필요한 것만 연다.
# cidr_list는 "출발지"(네트워크 안 VM) CIDR이다. 0.0.0.0/0을 넣으면 매 plan drift (1단계 확인). 목적지는 제한하지 못한다.
resource "cloudstack_egress_firewall" "this" {
  network_id = var.network_id

  # HTTP/HTTPS: apt 미러, GHCR·Docker Hub 이미지, k6 릴리스
  rule {
    cidr_list = [var.network_cidr]
    protocol  = "tcp"
    ports     = ["80", "443"]
  }

  # DNS (UDP, 응답이 큰 경우 TCP)
  rule {
    cidr_list = [var.network_cidr]
    protocol  = "udp"
    ports     = ["53"]
  }

  rule {
    cidr_list = [var.network_cidr]
    protocol  = "tcp"
    ports     = ["53"]
  }

  # NTP: 측정 시각 정확도
  rule {
    cidr_list = [var.network_cidr]
    protocol  = "udp"
    ports     = ["123"]
  }
}
