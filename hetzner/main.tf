# Нода кластера на Hetzner Cloud. ОС ставится не отсюда: сервер создаётся в rescue-режиме,
# в нём на диск пишется образ Talos (factory.talos.dev, schematic из cluster.env), дальше talosctl apply-config.
# Токен: export TF_VAR_hcloud_token=...
terraform {
  required_providers {
    hcloud = {
      source  = "hetznercloud/hcloud"
      version = "~> 1.60.1"
    }
  }
  required_version = ">= 1.3.0"
}

provider "hcloud" {
  token = var.hcloud_token
}

data "hcloud_ssh_key" "admin" {
  name = var.ssh_key_name
}

resource "hcloud_server" "node" {
  name        = var.node_name
  server_type = var.server_type
  location    = var.location
  image       = "ubuntu-24.04" # нужен только для создания сервера: в rescue-режиме диск перезаписывается образом Talos
  ssh_keys    = [data.hcloud_ssh_key.admin.id]
  rescue      = "linux64"

  public_net {
    ipv4_enabled = true
    ipv6_enabled = true
  }

  labels = {
    managed_by = "terraform"
    cluster    = "homelab"
  }

  lifecycle {
    ignore_changes = [image, ssh_keys, rescue, user_data]
  }
}
