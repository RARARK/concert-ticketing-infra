# 자원을 만들지 않는 렌더링 전용 모듈. VM 모듈은 이 결과(user_data)만 받는다.
# 렌더링을 VM 모듈과 분리해 두어, tests/cloudinit에서 가짜 값으로 렌더링해 YAML 파싱·bash -n·크기를 검사한다.
locals {
  # VM에 넣는 스크립트·설정 파일에서는 한 줄 전체가 주석인 줄(shebang 제외)을 뺀다.
  # user_data 크기 한도가 미확인이고 한글 주석은 글자당 3바이트라서다. 설명은 저장소 원본에 남는다.
  comment_line = "/(?m)^[ \\t]*#($|[^!].*$)\\n/"

  script = replace(templatefile("${path.module}/scripts/${var.role}.sh.tftpl", var.script_vars), local.comment_line, "")
  lib    = replace(file("${path.module}/scripts/lib.sh"), local.comment_line, "")

  files = [for f in var.files : merge(f, { content = replace(f.content, local.comment_line, "") })]

  ufw_rules = join("", [for r in var.ufw_rules : "${r.port} ${r.proto} ${r.from}\n"])

  user_data = templatefile("${path.module}/templates/cloud-config.tftpl", {
    role            = var.role
    ssh_public_keys = var.ssh_public_keys
    apt_mirror      = var.apt_mirror
    ufw_rules       = local.ufw_rules
    metadata_block  = var.metadata_block
    lib             = local.lib
    files           = local.files
    script          = local.script
  })
}
