#!/bin/bash
# ВНУТРИ nas-lab, под root. Бэкап системного диска (rpool+bpool+ESP+таблица разделов) в tank. Репетиция бэкапа перед заменой Ubuntu на Talos.
#   tank/os-backup/{rpool,bpool}   zfs send -R (все датасеты и снапшоты), приём с -u и БЕЗ mountpoint/canmount: ничего не монтируется
#   /tank/backups/nas-os/<тег>/    то, чего нет в ZFS: sfdisk, ESP (tar), efibootmgr, zfs get all, hostid, /etc/netplan, версии
# Повторный запуск с новым тегом делает инкрементальный send от предыдущего снапшота.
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
  # предыдущий снапшот тега bk*, существующий и на приёмнике (для инкремента)
  base=""; for s in $(zfs list -H -t snapshot -o name -s creation -d1 "$P" | sed 's/.*@//' | grep '^bk' | grep -v "^$TAG$" | tac); do
    zfs list -H "tank/os-backup/$P@$s" >/dev/null 2>&1 && { base=$s; break; }; done
  if [ -n "$base" ]; then step "$P: инкремент $base -> $TAG"; INC=(-I "$P@$base"); else step "$P: полный send"; INC=(); fi
  zfs send -R -c -v "${INC[@]}" "$P@$TAG" 2> "$META/send-$P.log" \
    | zfs receive -u -x mountpoint -x canmount -e tank/os-backup
  tail -2 "$META/send-$P.log"
done

step "результат"
zfs list -r -o name,used,refer,mountpoint,canmount tank/os-backup | head -30
zfs list -t snapshot -o name tank/os-backup/rpool/ROOT -r | tail -3
zpool list tank
step "готово, тег $TAG"
