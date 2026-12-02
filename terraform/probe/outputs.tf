output "ssh_public_ip" {
  description = "SSH 포트포워딩용 공용 IP"
  value       = cloudstack_ipaddress.ssh.ip_address
}

output "lb_public_ip" {
  description = "LB용 공용 IP"
  value       = cloudstack_ipaddress.lb.ip_address
}

output "probe_private_ip" {
  description = "CloudStack이 기록한 probe VM 사설 IP (지정값과 같아야 함)"
  value       = cloudstack_instance.probe.ip_address
}

output "probe_ip_requested" {
  description = "지정한 사설 IP"
  value       = var.probe_ip
}

output "ssh_command" {
  description = "SSH 접속 명령 (Windows)"
  value       = "ssh -p ${var.ssh_public_port} ubuntu@${cloudstack_ipaddress.ssh.ip_address}"
}
