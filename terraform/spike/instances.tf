locals {
  # Spike 앱 파일을 cloud-init write_files(b64)로 VM에 넣고 VM 안에서 이미지를 빌드한다.
  app_files = {
    "main.py"          = filebase64("${path.module}/app/main.py")
    "requirements.txt" = filebase64("${path.module}/app/requirements.txt")
    "Dockerfile"       = filebase64("${path.module}/app/Dockerfile")
  }
}

resource "cloudstack_instance" "web" {
  count = var.web_count

  name             = "spike-web-${count.index + 1}-${var.name_prefix}"
  display_name     = "spike-web-${count.index + 1}-${var.name_prefix}"
  service_offering = data.cloudstack_service_offering.web.id
  network_id       = cloudstack_network.spike.id
  template         = data.cloudstack_template.ubuntu.id
  zone             = data.cloudstack_zone.this.name
  root_disk_size   = var.root_disk_size
  start_vm         = true
  expunge          = true

  user_data = templatefile("${path.module}/templates/web.cloudinit.tftpl", {
    ssh_public_keys = var.ssh_public_keys
    app_files       = local.app_files
    app_version     = var.app_version
    web_workers     = var.web_workers
  })
}

resource "cloudstack_instance" "loadgen" {
  name             = "spike-loadgen-${var.name_prefix}"
  display_name     = "spike-loadgen-${var.name_prefix}"
  service_offering = data.cloudstack_service_offering.loadgen.id
  network_id       = cloudstack_network.spike.id
  template         = data.cloudstack_template.ubuntu.id
  zone             = data.cloudstack_zone.this.name
  root_disk_size   = var.root_disk_size
  start_vm         = true
  expunge          = true

  user_data = templatefile("${path.module}/templates/loadgen.cloudinit.tftpl", {
    ssh_public_keys = var.ssh_public_keys
    k6_version      = var.k6_version
  })
}
