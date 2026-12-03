output "user_data" {
  description = "렌더링된 cloud-config (비밀번호 포함 가능)"
  value       = local.user_data
  sensitive   = true
}

output "script" {
  description = "렌더링된 provision.sh (검사용, 비밀번호 없음)"
  value       = local.script
}
