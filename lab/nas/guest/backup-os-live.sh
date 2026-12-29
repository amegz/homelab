#!/bin/bash
# Под root, на самом NAS или в nas-lab. Бэкап ТОЛЬКО ЖИВОГО состояния системного диска (rpool+bpool+ESP+таблица разделов) в tank, БЕЗ истории снапшотов.
#   tank/os-backup/{rpool,bpool}/...  по датасету: zfs send -p -c <свежий снапшот> (без -R, старые autozsys_* не едут); приём -u без mountpoint/canmount: ничего не монтируется
#   /tank/backups/nas-os/<тег>/       то, чего нет в ZFS: sfdisk, ESP (tar), efibootmgr, zfs get all, hostid, /etc/netplan, версии
# Повторный запуск с новым тегом делает инкрементальный send (-i) от предыдущего bk*-снапшота, если он есть и на приёмнике.
set -euo pipefail
TAG="${1:-bk$(date +%Y%m%d-%H%M)}"
DISK="${DISK:-/dev/nvme0n1}"
META="/tank/backups/nas-os/$TAG"; mkdir -p "$META"; chmod 700 /tank/backups/nas-os
t0=$(date +%s); step(){ echo "[$(( $(date +%s)-t0 ))s] $*"; }

step "метаданные вне ZFS -> $META"
sfdisk -d "$DISK" > "$META/ptable.sfdisk"
lsblk -b -o NAME,SIZE,TYPE,PARTUUID,FSTYPE,MOUNTPOINT "$DISK" > "$META/lsblk.txt"
efibootmgr -v > "$META/efibootmgr.txt" 2>&1 || true
tar -C /boot/efi -cpf "$META/esp.tar" .
zfs get -r -H all rpool bpool > "$META/zfs-get-all.txt"
zpool get -H all rpool bpool > "$META/zpool-get-all.txt"
zpool status > "$META/zpool-status.txt"
hostid > "$META/hostid.txt"; cp -a /etc/machine-id /etc/hostname /etc/fstab "$META/" 2>/dev/null || true
tar -C /etc -cpf "$META/etc-netplan-ssh.tar" netplan ssh
uname -r > "$META/uname.txt"; zfs version > "$META/zfs-version.txt"; blkid > "$META/blkid.txt"
ls -la "$META"

zfs list -H tank/os-backup >/dev/null 2>&1 || zfs create -p -o mountpoint=none -o canmount=off tank/os-backup
for P in rpool bpool; do
  zfs snapshot -r "$P@$TAG"
  # zfs list выдаёт родителей раньше детей: приёмник обязан иметь родителя к моменту приёма ребёнка
  for ds in $(zfs list -H -o name -r "$P"); do
    dest="tank/os-backup/$ds"
    base=""; for s in $(zfs list -H -t snapshot -o name -s creation -d1 "$ds" | sed 's/.*@//' | grep '^bk' | grep -v "^$TAG$" | tac); do
      zfs list -H "$dest@$s" >/dev/null 2>&1 && { base=$s; break; }; done
    if [ -n "$base" ]; then INC=(-i "$ds@$base"); else INC=(); fi
    step "$ds -> $dest ${base:+(инкремент от $base)}"
    zfs send -p -c -v "${INC[@]}" "$ds@$TAG" 2>> "$META/send-$P.log" \
      | zfs receive -u -x mountpoint -x canmount "$dest"
  done
  tail -2 "$META/send-$P.log"
done

step "результат"
zfs list -r -o name,used,refer,mountpoint,canmount tank/os-backup | head -40
zfs list -t snapshot -r tank/os-backup -o name | wc -l
zpool list tank
step "готово, тег $TAG"
