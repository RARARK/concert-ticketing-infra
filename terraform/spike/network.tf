# Isolated Network + 가상 라우터.
# 가상 라우터는 네트워크에 첫 VM이 배치될 때(Implemented) CloudStack이 자동으로 만든다.
resource "cloudstack_network" "spike" {
  name             = "spike-${var.name_prefix}-net"
  display_text     = "Stage1 spike network (${var.name_prefix})"
  cidr             = var.network_cidr
  network_offering = var.network_offering
  zone             = data.cloudstack_zone.this.name
}

# 공용 IP (12절 결정 2): Source NAT IP를 is_source_nat data source로 찾지 않고,
# 이 네트워크에 IP를 따로 받아 id를 직접 참조한다.
# SSH(포트포워딩)용과 LB용을 분리해 같은 IP에 두 기능이 겹치는 문제를 피한다.
# 확인 필요: 이 환경에서 Isolated Network에 추가 IP 할당이 동작하는지 (배포 때 검증).
# 네트워크가 Implemented 상태가 된 뒤 할당되도록 VM 생성 이후로 순서를 둔다.
resource "cloudstack_ipaddress" "ssh" {
  network_id = cloudstack_network.spike.id

  depends_on = [cloudstack_instance.web, cloudstack_instance.loadgen]
}

resource "cloudstack_ipaddress" "lb" {
  network_id = cloudstack_network.spike.id

  depends_on = [cloudstack_instance.web, cloudstack_instance.loadgen]
}
