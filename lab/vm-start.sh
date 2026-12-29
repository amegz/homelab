#!/bin/bash
# Копия прода: q35 + SeaBIOS, virtio-blk/net, тот же MAC. Диск = overlay поверх бэкапа (бэкап не меняется).
# VNC только на 127.0.0.1:5930 (ssh -L 5930:127.0.0.1:5930 nas.example.com; в QEMU на NAS нет модуля spice). Serial -> serial.log, монитор -> mon.sock.
set -euo pipefail
D=/tank/VMs/test
exec qemu-system-x86_64 -name m-test -machine q35,accel=kvm -cpu host -smp 2 -m "${MEM:-6G}" \
  -drive file=$D/m-test-overlay.qcow2,if=none,id=d0,format=qcow2,cache=writeback \
  -device virtio-blk-pci,drive=d0,bootindex=1 \
  -netdev tap,id=n0,ifname=tap-t0,script=no,downscript=no \
  -device virtio-net-pci,netdev=n0,mac=02:00:00:00:00:07 \
  -vga std -vnc 127.0.0.1:30 \
  -serial file:$D/serial.log -monitor unix:$D/mon.sock,server,nowait \
  -pidfile $D/qemu.pid -daemonize "$@"
