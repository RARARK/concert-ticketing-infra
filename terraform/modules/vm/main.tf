# VM 1대 (redis·db·monitoring·loadgen). 사설 IP를 고정한다 (2026-12-03 작은 시험: 지정·재사용 동작 확인).
# user_data 변경은 plan에 그대로 보인다 (web과 달리 ignore_changes를 쓰지 않는다, 지시서 2-5).
resource "cloudstack_instance" "this" {
  name             = var.name
  display_name     = var.name
  service_offering = var.service_offering_id
  network_id       = var.network_id
  ip_address       = var.ip_address
  template         = var.template_id
  zone             = var.zone
  root_disk_size   = var.root_disk_size
  start_vm         = true
  expunge          = true
  user_data        = var.user_data
}
