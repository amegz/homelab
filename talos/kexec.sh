#!/bin/bash
# Запускать НА Ubuntu-ВМке под root (install.sh отдаёт его через `sudo bash -s`).
# Загружает Talos в RAM через kexec, диск не трогается.
# Env: SCHEMATIC_ID, TALOS_VERSION, IP_ARGS (обязательны; install.sh собирает IP_ARGS из cluster.env); CONSOLE.
#
# Выяснено в лабе:
#  * ip= БЕЗ имени устройства Talos привязывает к bond0 -> адрес не на той карте, ядро ждёт сеть 120 с;
#  * имя устройства должно быть eth0, поэтому net.ifnames=0 (в установленной системе он не нужен:
#    интерфейс там enp0s3, а сеть задаёт LinkAliasConfig по MAC из машинного конфига);
#  * последний console= становится /dev/console и получает логи Talos: на проде нужен tty0 (SPICE),
#    в лабе ttyS0 (serial.log) -> CONSOLE="console=tty0 console=ttyS0".
set -euo pipefail
: "${SCHEMATIC_ID:?}" "${TALOS_VERSION:?}" "${IP_ARGS:?}"
CONSOLE="${CONSOLE:-console=ttyS0 console=tty0}"
BASE="https://factory.talos.dev/image/$SCHEMATIC_ID/$TALOS_VERSION"

DEBIAN_FRONTEND=noninteractive apt-get install -y -qq kexec-tools >/dev/null
mkdir -p /root/talos && cd /root/talos
curl -sSfL -o vmlinuz      "$BASE/kernel-amd64"
curl -sSfL -o initramfs.xz "$BASE/initramfs-amd64.xz"
CMD="talos.platform=metal net.ifnames=0 $CONSOLE slab_nomerge pti=on consoleblank=0 printk.devkmsg=on selinux=1 module.sig_enforce=1 proc_mem.force_override=never $IP_ARGS"
kexec -l vmlinuz --initrd=initramfs.xz --command-line="$CMD"
sync
echo "kexec loaded; jumping into Talos in 1s"
nohup sh -c "sleep 1; kexec -e" >/dev/null 2>&1 &
