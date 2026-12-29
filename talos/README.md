# talos — ОС нод и сборка кластера

Ноды работают на [Talos Linux](https://www.talos.dev): shell и SSH нет, всё настраивается машинным конфигом через `talosctl`.
Версии, адреса и имена — в `../cluster.env`.

## Ноды

- `m` — control plane и рабочая нода под почту (taint `role=mail`);
- `n3` — воркер на Hetzner Cloud под GitLab (taint `role=git`);
- `nas` — домашний воркер с ZFS (taint `home`, метка `role=home`).

## Как собирается конфиг

`talosctl gen config`, затем патчи `talosctl machineconfig patch`. Значения в `*.tmpl` подставляются из `cluster.env`.

| Путь | Что |
|---|---|
| `config/00-reset.yaml` | удаляет сгенерированные документы, заменяемые своими |
| `config/10-cluster.yaml` | dual-stack подсети, без flannel и kube-proxy (CNI — Cilium), метки и taint `m` |
| `config/20-node.yaml.tmpl` | установка на диск, сеть (интерфейс по MAC), DNS, NTP |
| `config/30-storage.yaml` | раздел под Longhorn и его монтирование в kubelet |
| `config/firewall.optional.yaml` | необязательный входящий файрвол, не применяется и не проверялся |
| `config/schematic.yaml` | расширения образа для `factory.talos.dev` (нужны Longhorn) |
| `worker/hcloud/` | воркер на Hetzner: образ пишется на диск в rescue, затем `apply-config` |
| `worker/nas/` | воркер NAS: расширения `zfs` и `i915`, параметры в `nas.env` |

## Установка

1. Control plane: загрузить ноду в maintenance-режим, затем `./install.sh talos` (`install.sh` здесь: конфиг → `apply-config` → bootstrap etcd → kubeconfig).
2. Hetzner: создать сервер (`../hetzner/`), затем `worker/hcloud/install.sh <IP> <fqdn>`.
3. NAS: `PHASE=prepare API=<адрес> worker/nas/install.sh`, затем `PHASE=install API=<адрес> …`.

`apply-config` стирает целевой диск; `PHASE=prepare` позволяет сначала проверить, что увидит установщик.

Секреты кластера — `secrets.yaml` (создаётся при первой установке control plane, в git не идёт, нужен воркерам).
Сгенерированные конфиги, `kubeconfig` и `talosconfig` — в `_out/`.

## Патчи к работающим нодам

Живой конфиг правится точечно через `talosctl patch mc`. Команды — в заголовках файлов.

- `controlplane-apiserver-advertise.yaml` — объявляемый адрес apiserver = IPv4 (нужно с Talos v1.14.5, когда IPv6 идёт первым в адресах ноды);
- `controlplane-etcd-metrics.yaml` — метрики etcd на loopback;
- `worker/nas/20-bridge-patch.yaml` — мост `br0` для ВМок в LAN (вместе с `kube/cilium/nas-devices.yaml`);
- `worker/nas/22-kubelet-vm-disks.yaml` — каталог дисков ВМок в kubelet.

## Ключевые решения и ограничения

- Taint воркеру задаётся через `register-with-taints`: NodeRestriction не даёт kubelet менять taints своей ноды.
- IPv6 указан первым в адресах нод; первая подсеть сервисов при этом IPv4.
- Talos монтирует ZFS только под `/var`; модуль `zfs` при старте импортирует пулы сам.
- `talosctl upgrade` по умолчанию делает drain и упирается в PodDisruptionBudget единственных экземпляров; на одной control plane перед обновлением нужны снимок etcd и окно простоя.
- Версия расширения ZFS привязана к версии Talos (ядру).
