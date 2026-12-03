output "ids" {
  description = "web VM ID 목록"
  value       = cloudstack_instance.this[*].id
}

output "ip_addresses" {
  description = "CloudStack이 기록한 web 사설 IP 목록"
  value       = cloudstack_instance.this[*].ip_address
}
