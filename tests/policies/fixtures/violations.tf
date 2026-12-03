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

# ---------------------------------------------------------------------------
# CKV_DKU_4: 공용 SSH 포트(2201~2250) 출발지는 10.0.0.10/32만
# ---------------------------------------------------------------------------

# 변수 기본값으로 잘못된 CIDR(VPN 클라이언트 대역)을 넣은 경우: 변수여도 실패해야 한다
variable "bad_ssh_cidr" {
  type    = string
  default = "10.8.0.0/24"
}

variable "good_ssh_cidr" {
  type    = string
  default = "10.0.0.10/32"
}

resource "cloudstack_firewall" "bad_ssh_wide" {
  ip_address_id = "x"

  rule {
    cidr_list = ["10.0.0.10/32", "192.168.0.0/24"]
    protocol  = "tcp"
    ports     = ["2201-2241"]
  }
}

resource "cloudstack_firewall" "bad_ssh_var_default" {
  ip_address_id = "x"

  rule {
    cidr_list = [var.bad_ssh_cidr]
    protocol  = "tcp"
    ports     = ["2211"]
  }
}

resource "cloudstack_firewall" "good_ssh_var" {
  ip_address_id = "x"

  rule {
    cidr_list = [var.good_ssh_cidr]
    protocol  = "tcp"
    ports     = ["2201-2241"]
  }
}

# HTTP(80) 규칙은 SSH 범위와 겹치지 않으므로 출발지가 넓어도 DKU_4 대상이 아니다
resource "cloudstack_firewall" "good_http" {
  ip_address_id = "x"

  rule {
    cidr_list = ["10.0.0.10/32", "192.168.0.0/24"]
    protocol  = "tcp"
    ports     = ["80"]
  }
}

# ---------------------------------------------------------------------------
# CKV_DKU_5: 6379·5432·8000·9090·3000은 공용 IP에 열지 않는다
# ---------------------------------------------------------------------------

resource "cloudstack_firewall" "bad_redis_port" {
  ip_address_id = "x"

  rule {
    cidr_list = ["10.0.0.10/32"]
    protocol  = "tcp"
    ports     = ["6379"]
  }
}

# 범위 안에 5432가 들어가는 경우
resource "cloudstack_firewall" "bad_port_range" {
  ip_address_id = "x"

  rule {
    cidr_list = ["10.0.0.10/32"]
    protocol  = "tcp"
    ports     = ["5000-6000"]
  }
}

resource "cloudstack_port_forward" "bad_db_forward" {
  ip_address_id = "x"

  forward {
    protocol           = "tcp"
    private_port       = 5432
    public_port        = 15432
    virtual_machine_id = "x"
  }
}

resource "cloudstack_port_forward" "good_ssh_forward" {
  ip_address_id = "x"

  forward {
    protocol           = "tcp"
    private_port       = 22
    public_port        = 2201
    virtual_machine_id = "x"
  }
}

resource "cloudstack_loadbalancer_rule" "bad_app_lb" {
  name          = "x"
  ip_address_id = "x"
  algorithm     = "roundrobin"
  public_port   = 8000
  private_port  = 8000
  member_ids    = ["x"]
}

resource "cloudstack_loadbalancer_rule" "good_http_lb" {
  name          = "x"
  ip_address_id = "x"
  algorithm     = "roundrobin"
  public_port   = 80
  private_port  = 80
  member_ids    = ["x"]
}

# CKV_DKU_3 보강: 프로토콜은 tcp여도 포트가 사실상 전체면 실패
resource "cloudstack_egress_firewall" "bad_full_range" {
  network_id = "x"

  rule {
    cidr_list = ["192.168.0.0/24"]
    protocol  = "tcp"
    ports     = ["1-65535"]
  }
}
