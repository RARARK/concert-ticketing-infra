# Isolated Network. 가상 라우터는 첫 VM이 배치될 때(Implemented) CloudStack이 자동으로 만든다.
# 공용 IP·egress·방화벽은 VM 생성 뒤에 만들어야 하므로 edge 모듈로 분리했다 (1단계 530 오류).
resource "cloudstack_network" "this" {
  name             = "${var.name}-net"
  display_text     = "concert-ticketing network (${var.name})"
  cidr             = var.cidr
  network_offering = var.network_offering
  zone             = var.zone
}
