#!/bin/bash
# Лаба «NAS в миниатюре». Запускать на NAS под root (sudo).
#   vm.sh install   установка Ubuntu (autoinstall, ZFS-root) на NVMe. Диски tank НЕ подключены. Блокируется до конца установки.
#   vm.sh disk      загрузка с NVMe + 8 дисков tank (NODATA=1 — без них)
#   vm.sh rescue    live-ISO установщика с ssh для root (seed-rescue/) + NVMe + 8 дисков tank: аварийное восстановление NVMe
#   vm.sh stop      ACPI-выключение (через 90 с — kill)
#   vm.sh status
# Реальные диски NAS в ВМку не попадают никогда: только файлы из $LAB.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/lab.env"
MODE="${1:-disk}"; cd "$LAB"
alive(){ [ -f "$1" ] && kill -0 "$(cat "$1" 2>/dev/null)" 2>/dev/null; }

case "$MODE" in
status) alive qemu.pid && echo "nas-lab: запущена (pid $(cat qemu.pid))" || echo "nas-lab: остановлена"; exit 0;;
stop)
  [ -f seed.pid ] && kill "$(cat seed.pid)" 2>/dev/null || true
  alive qemu.pid || { echo "уже остановлена"; exit 0; }
  python3 -c "import socket;s=socket.socket(socket.AF_UNIX);s.connect('$LAB/mon.sock');s.send(b'system_powerdown\n')" || true
  for _ in $(seq 1 45); do alive qemu.pid || { echo "выключена"; exit 0; }; sleep 2; done
  kill "$(cat qemu.pid)"; echo "убита по таймауту"; exit 0;;
install|disk|rescue) ;;

*) echo "режим: install|disk|rescue|stop|status"; exit 2;;
esac

alive qemu.pid && { echo "ВМка уже запущена"; exit 1; }
[ -f nvme0.raw ] || { echo "нет дисков: ./create-disks.sh"; exit 1; }

# tap в br0
ip link show "$TAP" >/dev/null 2>&1 || ip tuntap add "$TAP" mode tap
ip link set "$TAP" master br0; ip link set "$TAP" up

ARGS=(-name nas-lab -machine q35,accel=kvm -cpu host -smp "$VCPU" -m "$MEM"
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd
  -drive if=pflash,format=raw,file="$LAB/OVMF_VARS.fd"
  -drive file="$LAB/nvme0.raw",if=none,id=nvm0,format=raw,cache=writeback
  -device nvme,serial="$NVME_SERIAL",drive=nvm0,bootindex=1
  -netdev tap,id=n0,ifname="$TAP",script=no,downscript=no -device virtio-net-pci,netdev=n0,mac="$MAC"
  -vga std -vnc "127.0.0.1:$VNC" -serial file:"$LAB/serial.log" -monitor unix:"$LAB/mon.sock",server,nowait
  -pidfile "$LAB/qemu.pid" -daemonize)

if [ "$MODE" != install ] && [ "${NODATA:-0}" != 1 ]; then
  # tank: SATA (AHCI) как на NAS, по 4 диска на два контроллера; серийники и wwn -> /dev/disk/by-id
  for c in 0 1; do ARGS+=(-device ahci,id=ahci$c); done
  for i in $(seq 1 "$DATA_N"); do
    c=$(( (i-1) / 4 )); p=$(( (i-1) % 4 ))
    ARGS+=(-drive file="$LAB/d$i.raw",if=none,id=d$i,format=raw,cache=writeback
           -device ide-hd,drive=d$i,bus=ahci$c.$p,serial=NASLABD0$i,wwn=0x5000cca098000$i$i$i)
  done
fi

if [ "$MODE" = install ] || [ "$MODE" = rescue ]; then
  # ядро/initrd из ISO напрямую (без перепаковки ISO), autoinstall по HTTP
  SEEDDIR=seed; NOREBOOT=(-no-reboot); [ "$MODE" = rescue ] && { SEEDDIR=seed-rescue; NOREBOOT=(); }
  if [ ! -f iso/vmlinuz ] || [ ! -f iso/initrd ]; then
    m=$(mktemp -d); mount -o loop,ro "$ISO" "$m"; cp "$m/casper/vmlinuz" "$m/casper/initrd" iso/; umount "$m"; rmdir "$m"
  fi
  : > serial.log
  [ -f seed.pid ] && kill "$(cat seed.pid)" 2>/dev/null || true
  python3 -m http.server "$SEED_PORT" --bind "$SEED_IP" --directory "$LAB/$SEEDDIR" >"$LAB/seed.log" 2>&1 &
  echo $! > seed.pid
  ARGS+=(-cdrom "$ISO" -kernel iso/vmlinuz -initrd iso/initrd "${NOREBOOT[@]}"
         -append "console=ttyS0 autoinstall ds=nocloud-net;s=http://$SEED_IP:$SEED_PORT/ ---")
fi

qemu-system-x86_64 "${ARGS[@]}"
echo "nas-lab ($MODE) запущена, pid $(cat qemu.pid); VNC 127.0.0.1:59$VNC, serial: $LAB/serial.log"

if [ "$MODE" = install ]; then
  while alive qemu.pid; do sleep 5; done
  kill "$(cat seed.pid)" 2>/dev/null || true
  echo "установка завершена (qemu вышла); дальше: vm.sh disk"
fi
