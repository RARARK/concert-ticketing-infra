# Checkov 사용자 정의 정책 자체 시험용 예제. 실제 배포 코드가 아니다 (terraform/ 밖에 둔다).
# bad_*는 정책 위반(FAILED), good_*는 통과(PASSED)가 나와야 한다.

resource "cloudstack_firewall" "bad_open" {
  ip_address_id = "x"

  rule {
    cidr_list = ["0.0.0.0/0"]
    protocol  = "tcp"
    ports     = ["22"]
  }
}

resource "cloudstack_firewall" "good_vpn" {
  ip_address_id = "x"

  rule {
    cidr_list = ["10.0.0.10/32"]
    protocol  = "tcp"
    ports     = ["2201-2210"]
  }
}

data "cloudstack_service_offering" "bad_large" {
  filter {
    name  = "name"
    value = "^Large$"
  }
}

data "cloudstack_service_offering" "good_small" {
  filter {
    name  = "name"
    value = "^Small$"
  }
}

resource "cloudstack_egress_firewall" "bad_all" {
  network_id = "x"

  rule {
    cidr_list = ["192.168.0.0/24"]
    protocol  = "all"
  }
}

resource "cloudstack_egress_firewall" "good_tcp" {
  network_id = "x"

  rule {
    cidr_list = ["192.168.0.0/24"]
    protocol  = "tcp"
    ports     = ["443"]
  }
}
