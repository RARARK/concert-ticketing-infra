# 도구(run_case.sh, run_d.sh, measure_rebuild.sh, deploy-web.sh)는 공용 IP를 하드코딩하지 않고 여기서 받는다
# (공용 IP는 재구축마다 바뀔 수 있다. 2026-12-03 작은 시험). 비밀번호는 내보내지 않는다.

output "network_id" {
  description = "네트워크 ID. 재구축마다 바뀐다 → 도구의 배포별 known_hosts 파일 이름에 쓴다 (지시서 2-11)"
  value       = module.network.id
}

output "ssh_public_ip" {
  description = "SSH 포트포워딩용 공용 IP"
  value       = module.edge.ssh_public_ip
}

output "lb_public_ip" {
  description = "LB용 공용 IP (서비스 진입점, 80)"
  value       = module.edge.lb_public_ip
}

output "ssh_ports" {
  description = "VM별 SSH 공용 포트"
  value = merge(
    { for i, p in local.web_ssh_ports : "web-${i + 1}" => p },
    {
      "redis-1"  = local.ssh_port.redis
      "db-1"     = local.ssh_port.db
      monitoring = local.ssh_port.monitoring
      loadgen    = local.ssh_port.loadgen
    },
    var.redis_replica_enabled ? { "redis-2" = local.ssh_port.redis_replica } : {},
    var.db_replica_enabled ? { "db-2" = local.ssh_port.db_replica } : {},
  )
}

output "private_ips" {
  description = "VM별 사설 IP (CloudStack이 기록한 값, 지정값과 같아야 함)"
  value = merge(
    { for i, ip in module.web.ip_addresses : "web-${i + 1}" => ip },
    {
      "redis-1"  = module.redis.ip_address
      "db-1"     = module.db.ip_address
      monitoring = module.monitoring.ip_address
      loadgen    = module.loadgen.ip_address
    },
    { for m in module.redis_replica : "redis-2" => m.ip_address },
    { for m in module.db_replica : "db-2" => m.ip_address },
  )
}

output "app_image" {
  description = "새로 만들어지는 web이 쓸 앱 이미지 (실행 중 이미지는 deploy-web.sh check로 비교)"
  value       = var.app_image
}

output "user_data_sizes" {
  description = "역할별 user_data 크기 (문자 수, base64 전). CloudStack 한도 미확인 → 크기 추적용"
  value = {
    web        = [for m in module.cloudinit_web : length(m.user_data)]
    redis      = [for m in module.cloudinit_redis : length(m.user_data)]
    db         = length(module.cloudinit_db.user_data)
    db_replica = [for m in module.cloudinit_db_replica : length(m.user_data)]
    monitoring = length(module.cloudinit_monitoring.user_data)
    loadgen    = length(module.cloudinit_loadgen.user_data)
  }
  sensitive = true
}
