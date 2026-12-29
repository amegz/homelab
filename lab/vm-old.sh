#!/bin/bash
# Старая Ubuntu (Carbonio) из бэкапа old-server.qcow2 как обычная ВМка. Бэкап не меняется: диск = overlay.
#   vm-old.sh lab  -> tap-t0 в лабораторном netns (родная статика 203.0.113.10/31; нужен netns-up.sh)
#   vm-old.sh lan  -> tap-old в общем бридже br0 (домашний LAN, сеть по DHCP; настроено внутри образа)
# VNC только на 127.0.0.1:5932 (ssh -L 5932:127.0.0.1:5932 nas.example.com). Serial -> serial.log, монитор -> mon.sock.
set -euo pipefail
D=/tank/VMs/old; MODE="${1:-lan}"
[ -f $D/m-old.qcow2 ] || qemu-img create -q -f qcow2 -b /tank/VMs/old-server.qcow2 -F qcow2 $D/m-old.qcow2
if [ "$MODE" = lan ]; then
  ip link show tap-old >/dev/null 2>&1 || { ip tuntap add tap-old mode tap; }
  ip link set tap-old master br0; ip link set tap-old up; TAP=tap-old
else TAP=tap-t0; fi
exec qemu-system-x86_64 -name m-old -machine q35,accel=kvm -cpu host -smp 4 -m "${MEM:-8G}" \
  -drive file=$D/m-old.qcow2,if=none,id=d0,format=qcow2,cache=writeback -device virtio-blk-pci,drive=d0,bootindex=1 \
  -netdev tap,id=n0,ifname=$TAP,script=no,downscript=no -device virtio-net-pci,netdev=n0,mac=02:00:00:00:00:07 \
  -vga std -vnc 127.0.0.1:32 -serial file:$D/serial.log -monitor unix:$D/mon.sock,server,nowait \
  -pidfile $D/qemu.pid -daemonize
