output "id" {
  description = "VM ID"
  value       = cloudstack_instance.this.id
}

output "ip_address" {
  description = "CloudStack이 기록한 사설 IP (지정값과 같아야 함)"
  value       = cloudstack_instance.this.ip_address
}
