#!/bin/bash
# Нода 2 (воркер): UEFI (OVMF), 3G, MAC 02:00:00:00:00:0a, VNC 127.0.0.1:5931, serial2.log, mon2.sock.
#   vm2-start.sh install  -> загрузка kernel/initramfs Talos напрямую (maintenance mode, диск пустой)
#   vm2-start.sh disk     -> загрузка с диска (после установки)
set -euo pipefail
D=/tank/VMs/test; MODE="${1:-disk}"
[ -f $D/node2.qcow2 ] || qemu-img create -q -f qcow2 $D/node2.qcow2 40G
[ -f $D/node2-vars.fd ] || cp /usr/share/OVMF/OVMF_VARS_4M.fd $D/node2-vars.fd
EXTRA=()
[ "$MODE" = install ] && EXTRA=(-kernel $D/talos2/vmlinuz -initrd $D/talos2/initramfs.xz \
  -append "talos.platform=metal console=tty0 console=ttyS0 slab_nomerge pti=on consoleblank=0 printk.devkmsg=on selinux=1 module.sig_enforce=1 proc_mem.force_override=never")
exec qemu-system-x86_64 -name m-test2 -machine q35,accel=kvm -cpu host -smp 2 -m 3G \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
  -drive if=pflash,format=raw,file=$D/node2-vars.fd \
  -drive file=$D/node2.qcow2,if=none,id=d0,format=qcow2 -device virtio-blk-pci,drive=d0,bootindex=1 \
  -netdev tap,id=n0,ifname=tap-t1,script=no,downscript=no \
  -device virtio-net-pci,netdev=n0,mac=02:00:00:00:00:0a \
  -vga std -vnc 127.0.0.1:31 -serial file:$D/serial2.log -monitor unix:$D/mon2.sock,server,nowait \
  -pidfile $D/qemu2.pid -daemonize "${EXTRA[@]}"
