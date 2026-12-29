#!/bin/bash
# Создать (sparse) диски лабы: nvme0.raw, d1..dN.raw, OVMF_VARS. Существующие НЕ перезаписывает (FORCE=1 — пересоздать всё).
# Запускать на NAS (root не нужен: каталог принадлежит admin).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/lab.env"
cd "$LAB"
if [ "${FORCE:-0}" != 1 ] && ls nvme0.raw d1.raw >/dev/null 2>&1; then
  echo "диски уже есть (FORCE=1 — пересоздать)"; exit 0
fi
[ -f qemu.pid ] && kill -0 "$(cat qemu.pid 2>/dev/null)" 2>/dev/null && { echo "ВМка запущена, останови: vm.sh stop"; exit 1; }
rm -f nvme0.raw d?.raw OVMF_VARS.fd
truncate -s "$NVME_SIZE" nvme0.raw
for i in $(seq 1 "$DATA_N"); do truncate -s "$DATA_SIZE" "d$i.raw"; done
cp /usr/share/OVMF/OVMF_VARS_4M.fd OVMF_VARS.fd
ls -ls nvme0.raw d?.raw OVMF_VARS.fd
