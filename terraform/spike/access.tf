locals {
  http_allowed_cidrs = length(var.http_allowed_cidrs) > 0 ? var.http_allowed_cidrs : [var.vpn_cidr, var.network_cidr]
  ssh_port_loadgen   = var.ssh_port_base + 10
}

# SSH 포트포워딩 (ssh IP): web-N → base+N, loadgen → base+10 (기본 2201, 2202, 2210)
resource "cloudstack_port_forward" "ssh" {
  ip_address_id = cloudstack_ipaddress.ssh.id

  dynamic "forward" {
    for_each = cloudstack_instance.web

    content {
      protocol           = "tcp"
      private_port       = 22
      public_port        = var.ssh_port_base + forward.key + 1
      virtual_machine_id = forward.value.id
    }
  }

  forward {
    protocol           = "tcp"
    private_port       = 22
    public_port        = local.ssh_port_loadgen
    virtual_machine_id = cloudstack_instance.loadgen.id
  }
}

# Ingress 방화벽: SSH (ssh IP, VPN 대역만)
resource "cloudstack_firewall" "ssh" {
  ip_address_id = cloudstack_ipaddress.ssh.id

  rule {
    cidr_list = [var.vpn_cidr]
    protocol  = "tcp"
    ports     = ["${var.ssh_port_base + 1}-${local.ssh_port_loadgen}"]
  }
}

# Ingress 방화벽: HTTP (lb IP, VPN 대역 + 네트워크 내부(loadgen Hairpin 시험용))
resource "cloudstack_firewall" "http" {
  ip_address_id = cloudstack_ipaddress.lb.id

  rule {
    cidr_list = local.http_allowed_cidrs
    protocol  = "tcp"
    ports     = ["80"]
  }
}

# Egress: 오퍼링 기본 정책이 차단(egressdefaultpolicy=false)이라 필요한 프로토콜·포트만 연다.
# 주의: cloudstack_egress_firewall의 cidr_list는 "출발지"(네트워크 안의 VM) CIDR이다.
# 0.0.0.0/0을 넣어도 CloudStack이 네트워크 CIDR로 저장해 매 plan마다 drift가 생긴다(2026-12-01 확인).
# provider 0.5.0에는 목적지 CIDR 속성이 없어 목적지는 전체다
# (apt 미러·Docker Hub·PyPI·GitHub CDN의 IP가 고정되지 않으므로 의도와도 맞다).
# 2026-12-01 1차 apply: 네트워크 생성 직후(가상 라우터 생성 전) 만들다가 tcp 80/443 규칙이 errorcode 530으로 실패.
# VM 생성(= 네트워크 Implemented, 가상 라우터 생성) 이후에 만들도록 순서를 둔다.
resource "cloudstack_egress_firewall" "spike" {
  network_id = cloudstack_network.spike.id

  depends_on = [cloudstack_instance.web, cloudstack_instance.loadgen]

  # HTTP/HTTPS: apt, Docker 이미지, pip, k6 릴리스 다운로드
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

  # NTP: 측정 타임스탬프 정확도를 위한 시간 동기화
  rule {
    cidr_list = [var.network_cidr]
    protocol  = "udp"
    ports     = ["123"]
  }
}
