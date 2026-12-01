# 가상 라우터 LB: 공용 IP 80 → web 80 (라운드로빈)
# provider 0.5.0의 이 리소스에는 헬스체크 설정 속성이 없다 (schema 확인).
# 장애 백엔드 자동 제외 여부는 8절 C에서 측정한다.
resource "cloudstack_loadbalancer_rule" "http" {
  name          = "spike-http-${var.name_prefix}"
  description   = "stage1 spike web LB"
  ip_address_id = cloudstack_ipaddress.lb.id
  network_id    = cloudstack_network.spike.id
  algorithm     = "roundrobin"
  protocol      = "tcp"
  public_port   = 80
  private_port  = 80
  member_ids    = cloudstack_instance.web[*].id
}
