variable "hcloud_token" {
  description = "Токен Hetzner Cloud API (TF_VAR_hcloud_token)"
  type        = string
  sensitive   = true
}

variable "node_name" {
  description = "Имя сервера в Hetzner (hostname Talos задаётся отдельно, в конфиге воркера)"
  type        = string
}

variable "server_type" {
  description = "Тип сервера. Тип сервера Hetzner"
  type        = string
  default     = "cpx32"
}

variable "location" {
  type    = string
  default = "nbg1"
}

variable "ssh_key_name" {
  description = "Имя существующего SSH-ключа в Hetzner (нужен только для rescue-режима при установке Talos)"
  type        = string
  default     = "<SSH_KEY_NAME>"
}
