# 기존 자원 조회. 조회 방식은 수업 저장소 w1-environment / w3-ha-keepalived 에서 실제 배포로 검증된 것이다.

data "cloudstack_zone" "this" {
  filter {
    name  = "name"
    value = var.zone
  }
}

data "cloudstack_template" "ubuntu" {
  template_filter = "featured"

  # filter.value 는 정규식이다. 앵커가 없으면 Ubuntu_24.04_VSCode-basic 등이 선택될 수 있다.
  filter {
    name  = "name"
    value = "^${var.template_name}$"
  }
}

data "cloudstack_service_offering" "web" {
  filter {
    name  = "name"
    value = "^${var.web_offering}$"
  }
}

data "cloudstack_service_offering" "loadgen" {
  filter {
    name  = "name"
    value = "^${var.loadgen_offering}$"
  }
}
