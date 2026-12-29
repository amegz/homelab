output "ipv4" {
  value = hcloud_server.node.ipv4_address
}

output "ipv6" {
  description = "Сеть /64; адрес ноды — ::1"
  value       = hcloud_server.node.ipv6_address
}

output "ipv6_network" {
  value = hcloud_server.node.ipv6_network
}

output "server_id" {
  value = hcloud_server.node.id
}
