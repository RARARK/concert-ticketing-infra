output "id" {
  description = "네트워크 ID (재구축마다 바뀐다. 도구의 known_hosts 파일 이름에 쓴다)"
  value       = cloudstack_network.this.id
}
