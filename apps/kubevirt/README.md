# Виртуальные машины (KubeVirt)

**Компоненты:** KubeVirt, CDI, local-path-provisioner (StorageClass `nas-local`), Multus, набор типов и предпочтений ВМок.

**Устройство**
- Всё на ноде `nas` (нужен `/dev/kvm`); ВМки — в namespace `vms`.
- Диски — `nas-local` (`/var/lib/vm-disks` на NVMe).
- Сети: pod (NAT через Cilium), `isolated` (мост `br-iso` без uplink, адреса статические), `lan` (мост `br0`, адрес от роутера).
- `vm-placement.yaml` (MutatingAdmissionPolicy) добавляет launcher-подам toleration `home`.

**Установка**
- `install.sh`; Multus ставится отдельно: `kubectl apply -f apps/kubevirt/multus.yaml` (нужен `cni.exclusive=false` у Cilium).
- Для `lan`: мост `br0` (`talos/worker/nas/20-bridge-patch.yaml`) и `kube/cilium/nas-devices.yaml`.
- `vm-windows.yaml` — шаблон Windows 11 (инструкция в файле).

**Особенности**
- Постоянные vTPM/EFI требуют PV типа `local` и kubelet extraMount (`talos/worker/nas/22-kubelet-vm-disks.yaml`).
- Типы (`instancetypes.yaml`) и предпочтения (`preferences.yaml`) ведутся в репозитории, автодеплой выключен.
- MAC интерфейсов в сети `lan` задавать явно.
