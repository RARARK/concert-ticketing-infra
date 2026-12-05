variable "role" {
  description = "VM 역할. scripts/<role>.sh.tftpl을 프로비저닝 스크립트로 쓴다."
  type        = string

  validation {
    condition     = contains(["web", "redis", "db", "db_replica", "monitoring", "loadgen"], var.role)
    error_message = "role은 web·redis·db·db_replica·monitoring·loadgen 중 하나여야 한다."
  }
}

variable "ssh_public_keys" {
  description = "ubuntu 계정에 등록할 SSH 공개키 목록"
  type        = list(string)
}

variable "apt_mirror" {
  description = "apt 기본 미러 URI"
  type        = string
}

variable "ufw_rules" {
  description = "호스트 ufw 허용 규칙 (기본 deny incoming)"
  type = list(object({
    port  = number
    proto = string
    from  = string
  }))
}

variable "files" {
  description = "역할별로 추가할 파일 (설정·환경변수 파일). content는 평문"
  type = list(object({
    path        = string
    permissions = string
    content     = string
  }))
  default = []
}

variable "script_vars" {
  description = "scripts/<role>.sh.tftpl 렌더링 변수"
  type        = any
  default     = {}
}

variable "metadata_block" {
  description = "true면 root가 아닌 프로세스의 가상 라우터 메타데이터(80)·비밀번호 서버(8080) 접속을 ufw로 거부한다 (S1 user_data 노출 완화)"
  type        = bool
  default     = true
}
