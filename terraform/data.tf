# 기존 자원 조회 (1단계 Spike에서 실제 배포로 검증한 방식)

data "cloudstack_zone" "this" {
  filter {
    name  = "name"
    value = var.zone
  }
}

data "cloudstack_template" "ubuntu" {
  template_filter = "featured"

  # filter.value는 정규식이다. 앵커가 없으면 Ubuntu_24.04_VSCode-basic 등이 선택될 수 있다.
  filter {
    name  = "name"
    value = "^${var.template_name}$"
  }
}

data "cloudstack_service_offering" "small" {
  filter {
    name  = "name"
    value = "^${var.small_offering}$"
  }
}

data "cloudstack_service_offering" "medium" {
  filter {
    name  = "name"
    value = "^${var.medium_offering}$"
  }
}
