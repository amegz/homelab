# hetzner — сервер воркера в Hetzner Cloud

Terraform создаёт один сервер (`hcloud_server.node`) с IPv4 и IPv6, загруженный в rescue-режим.
Talos отсюда не ставится: образ на диск пишет `talos/worker/hcloud/install.sh`.

```
export TF_VAR_hcloud_token=...
terraform init
terraform apply -var node_name=<имя> -var ssh_key_name=<имя SSH-ключа в Hetzner>
```

- SSH-ключ должен уже существовать в проекте Hetzner (нужен только для rescue).
- `image`, `ssh_keys`, `rescue` и `user_data` в `ignore_changes`: после установки Talos Terraform не должен пересоздавать сервер.
- Выходы: `ipv4`, `ipv6`, `ipv6_network`, `server_id`.
- Состояние и `*.tfvars` в git не идут.
