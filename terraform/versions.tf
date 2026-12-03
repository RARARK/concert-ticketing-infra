terraform {
  required_version = ">= 1.6.0"

  required_providers {
    cloudstack = {
      source  = "cloudstack/cloudstack"
      version = "~> 0.5.0"
    }

    # Redis·PostgreSQL·Grafana 비밀번호 생성 (값은 state에만 남는다. state는 커밋하지 않는다)
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9.0"
    }
  }
}
