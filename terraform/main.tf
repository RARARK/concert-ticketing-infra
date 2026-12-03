# 2A 구성 (지시서 2-1): network → VM(web×N, redis-1, db-1, monitoring, loadgen) → edge(공용 IP·방화벽·LB·egress)
# 사설 IP·포트는 locals.tf, cloud-config는 cloudinit.tf에서 정한다.

locals {
  name = "ct-${var.name_prefix}"

  vm_common = {
    network_id     = module.network.id
    template_id    = data.cloudstack_template.ubuntu.id
    zone           = data.cloudstack_zone.this.name
    root_disk_size = var.root_disk_size
  }
}

module "network" {
  source = "./modules/network"

  name             = local.name
  cidr             = var.network_cidr
  network_offering = var.network_offering
  zone             = data.cloudstack_zone.this.name
}

module "web" {
  source = "./modules/web"

  name                = "${local.name}-web"
  ip_addresses        = local.web_ips
  user_data           = module.cloudinit_web[*].user_data
  service_offering_id = data.cloudstack_service_offering.small.id
  network_id          = local.vm_common.network_id
  template_id         = local.vm_common.template_id
  zone                = local.vm_common.zone
  root_disk_size      = local.vm_common.root_disk_size
}

module "redis" {
  source = "./modules/vm"

  name                = "${local.name}-redis-1"
  ip_address          = local.redis_ip
  user_data           = module.cloudinit_redis.user_data
  service_offering_id = data.cloudstack_service_offering.small.id
  network_id          = local.vm_common.network_id
  template_id         = local.vm_common.template_id
  zone                = local.vm_common.zone
  root_disk_size      = local.vm_common.root_disk_size
}

module "db" {
  source = "./modules/vm"

  name                = "${local.name}-db-1"
  ip_address          = local.db_ip
  user_data           = module.cloudinit_db.user_data
  service_offering_id = data.cloudstack_service_offering.small.id
  network_id          = local.vm_common.network_id
  template_id         = local.vm_common.template_id
  zone                = local.vm_common.zone
  root_disk_size      = local.vm_common.root_disk_size
}

module "monitoring" {
  source = "./modules/vm"

  name                = "${local.name}-monitoring"
  ip_address          = local.monitoring_ip
  user_data           = module.cloudinit_monitoring.user_data
  service_offering_id = data.cloudstack_service_offering.small.id
  network_id          = local.vm_common.network_id
  template_id         = local.vm_common.template_id
  zone                = local.vm_common.zone
  root_disk_size      = local.vm_common.root_disk_size
}

module "loadgen" {
  source = "./modules/vm"

  name                = "${local.name}-loadgen"
  ip_address          = local.loadgen_ip
  user_data           = module.cloudinit_loadgen.user_data
  service_offering_id = data.cloudstack_service_offering.medium.id
  network_id          = local.vm_common.network_id
  template_id         = local.vm_common.template_id
  zone                = local.vm_common.zone
  root_disk_size      = local.vm_common.root_disk_size
}

module "edge" {
  source = "./modules/edge"

  name            = local.name
  network_id      = module.network.id
  network_cidr    = var.network_cidr
  vpn_cidr        = var.vpn_cidr
  web_ids         = module.web.ids
  lb_private_port = local.haproxy_port
  lb_algorithm    = var.lb_algorithm

  ssh_forwards = concat(
    [for i, id in module.web.ids : { public_port = local.web_ssh_ports[i], vm_id = id }],
    [
      { public_port = local.ssh_port.redis, vm_id = module.redis.id },
      { public_port = local.ssh_port.db, vm_id = module.db.id },
      { public_port = local.ssh_port.monitoring, vm_id = module.monitoring.id },
      { public_port = local.ssh_port.loadgen, vm_id = module.loadgen.id },
    ],
  )

  # 공용 IP·egress는 VM 생성(가상 라우터 생성) 뒤에 만든다 (1단계 530 오류)
  depends_on = [module.web, module.redis, module.db, module.monitoring, module.loadgen]
}
