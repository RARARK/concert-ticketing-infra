output "ssh_public_ip" {
  description = "SSH 포트포워딩용 공용 IP (재구축마다 바뀔 수 있다)"
  value       = cloudstack_ipaddress.ssh.ip_address
}

output "lb_public_ip" {
  description = "LB용 공용 IP (재구축마다 바뀔 수 있다)"
  value       = cloudstack_ipaddress.lb.ip_address
}
