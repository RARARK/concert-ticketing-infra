# 2단계 작은 시험(probe): VM 1대 + SSH 포트포워딩 + 가상 라우터 LB 규칙.
# 본구축과 같은 대역·같은 IP(.11)·같은 SSH 공용 포트(2201)로 확인하고 destroy한다.
# egress는 만들지 않는다 (외부 설치 없음. 80번 서버는 Ubuntu 기본 python3 사용).

data "cloudstack_zone" "this" {
  filter {
    name  = "name"
    value = var.zone
  }
}

data "cloudstack_template" "ubuntu" {
  template_filter = "featured"

  filter {
    name  = "name"
    value = "^${var.template_name}$"
  }
}

data "cloudstack_service_offering" "probe" {
  filter {
    name  = "name"
    value = "^${var.offering}$"
  }
}

resource "cloudstack_network" "probe" {
  name             = "probe-${var.name_prefix}-net"
  display_text     = "Stage2 probe network (${var.name_prefix})"
  cidr             = var.network_cidr
  network_offering = var.network_offering
  zone             = data.cloudstack_zone.this.name
}

# 확인 대상: ip_address 지정이 실제로 붙는지 (provider 스키마에는 optional+computed로 존재, 1단계는 DHCP)
resource "cloudstack_instance" "probe" {
  name             = "probe-1-${var.name_prefix}"
  display_name     = "probe-1-${var.name_prefix}"
  service_offering = data.cloudstack_service_offering.probe.id
  network_id       = cloudstack_network.probe.id
  ip_address       = var.probe_ip
  template         = data.cloudstack_template.ubuntu.id
  zone             = data.cloudstack_zone.this.name
  root_disk_size   = 20
  start_vm         = true
  expunge          = true

  user_data = templatefile("${path.module}/templates/probe.cloudinit.tftpl", {
    ssh_public_keys = var.ssh_public_keys
    probe_marker    = var.probe_marker
  })
}

# 공용 IP 2개 (1단계와 같은 방식: VM 이후 할당, SSH용·LB용 분리)
resource "cloudstack_ipaddress" "ssh" {
  network_id = cloudstack_network.probe.id
  depends_on = [cloudstack_instance.probe]
}

resource "cloudstack_ipaddress" "lb" {
  network_id = cloudstack_network.probe.id
  depends_on = [cloudstack_instance.probe]
}

resource "cloudstack_port_forward" "ssh" {
  ip_address_id = cloudstack_ipaddress.ssh.id

  forward {
    protocol           = "tcp"
    private_port       = 22
    public_port        = var.ssh_public_port
    virtual_machine_id = cloudstack_instance.probe.id
  }
}

resource "cloudstack_firewall" "ssh" {
  ip_address_id = cloudstack_ipaddress.ssh.id

  rule {
    cidr_list = [var.vpn_cidr]
    protocol  = "tcp"
    ports     = [tostring(var.ssh_public_port)]
  }
}

# HTTP: VPN + 네트워크 내부(Hairpin) — 본구축 설계와 같음
resource "cloudstack_firewall" "http" {
  ip_address_id = cloudstack_ipaddress.lb.id

  rule {
    cidr_list = [var.vpn_cidr, var.network_cidr]
    protocol  = "tcp"
    ports     = ["80"]
  }
}

resource "cloudstack_loadbalancer_rule" "http" {
  name          = "probe-http-${var.name_prefix}"
  description   = "stage2 probe LB (source address check)"
  ip_address_id = cloudstack_ipaddress.lb.id
  network_id    = cloudstack_network.probe.id
  algorithm     = "roundrobin"
  protocol      = "tcp"
  public_port   = 80
  private_port  = 80
  member_ids    = [cloudstack_instance.probe.id]
}
