output "ssh_public_ip" {
  description = "SSH 포트포워딩용 공용 IP (재생성 시 바뀔 수 있음)"
  value       = cloudstack_ipaddress.ssh.ip_address
}

output "lb_public_ip" {
  description = "LB용 공용 IP (재생성 시 바뀔 수 있음)"
  value       = cloudstack_ipaddress.lb.ip_address
}

output "lb_url" {
  description = "LB 주소"
  value       = "http://${cloudstack_ipaddress.lb.ip_address}/"
}

output "web_private_ips" {
  description = "web VM 사설 IP (D: loadgen에서 직접 부하용)"
  value       = { for vm in cloudstack_instance.web : vm.name => vm.ip_address }
}

output "loadgen_private_ip" {
  description = "loadgen VM 사설 IP"
  value       = cloudstack_instance.loadgen.ip_address
}

output "ssh_commands" {
  description = "SSH 접속 명령 (VPN 연결 후 Windows PowerShell에서 먼저 시도)"
  value = merge(
    { for i, vm in cloudstack_instance.web : vm.name => "ssh -p ${var.ssh_port_base + i + 1} ubuntu@${cloudstack_ipaddress.ssh.ip_address}" },
    { (cloudstack_instance.loadgen.name) = "ssh -p ${local.ssh_port_loadgen} ubuntu@${cloudstack_ipaddress.ssh.ip_address}" }
  )
}

output "network_id" {
  description = "Isolated Network ID"
  value       = cloudstack_network.spike.id
}
