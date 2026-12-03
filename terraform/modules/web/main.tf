# web VM (HAProxy + 앱). 사설 IP 고정.
# user_data 변경은 무시한다 (지시서 2-5): 이미지 갱신은 tools/deploy-web.sh로 한 대씩 하고,
# app_image 변수는 최신 배포 태그로 유지한다 → 새로 만들어지는 web(web-3 추가, 재구축)만 새 user_data로 뜬다.
# 대가: HAProxy·ufw 등 web cloud-init 변경도 plan에 보이지 않는다 → 바꾸면 -replace로 한 대씩 다시 만든다.
resource "cloudstack_instance" "this" {
  count = length(var.ip_addresses)

  name             = "${var.name}-${count.index + 1}"
  display_name     = "${var.name}-${count.index + 1}"
  service_offering = var.service_offering_id
  network_id       = var.network_id
  ip_address       = var.ip_addresses[count.index]
  template         = var.template_id
  zone             = var.zone
  root_disk_size   = var.root_disk_size
  start_vm         = true
  expunge          = true
  user_data        = var.user_data[count.index]

  lifecycle {
    ignore_changes = [user_data]
  }
}
