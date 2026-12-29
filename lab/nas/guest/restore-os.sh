#!/bin/bash
# АВАРИЙНОЕ ВОССТАНОВЛЕНИЕ системного NVMe из бэкапа tank/os-backup (репетиция отката «Talos -> Ubuntu»). Запускать в LIVE-окружении
# (Ubuntu live/installer, ZFS доступен) под root. СТИРАЕТ $DISK целиком.
#   restore-os.sh <тег> <каталог-метаданных>     напр.:  restore-os.sh bk2 /root/meta/bk2
# Каталог метаданных — копия /tank/backups/nas-os/<тег> (sfdisk, blkid, esp.tar, zfs-get-all, zpool-get-all, zpool-status, hostid),
# ХРАНИТЬ ЕЁ ВНЕ ПУЛА. Данные берутся zfs send -R из tank/os-backup/{rpool,bpool}@<тег> (пул tank импортируется БЕЗ монтирования).
# Узнанные ловушки: (1) GUID пересозданного bpool новый -> ESP-заглушка grub старая: нужны grub-install и update-grub в chroot;
# (2) при приёме бэкапа mountpoint/canmount были исключены (-x) -> применяются заново из zfs-get-all.txt; (3) hostid пулов = hostid системы.
set -euo pipefail
TAG="${1:?тег бэкапа, напр. bk2}"; META="${2:?каталог метаданных}"
DISK="${DISK:-/dev/nvme0n1}"; EXPECT_SERIAL="${EXPECT_SERIAL:-NASLAB0001}"; ALT=/mnt/rest
t0=$(date +%s); step(){ echo "[$(( $(date +%s)-t0 ))s] $*"; }
[ "$(id -u)" = 0 ] || { echo "нужен root"; exit 1; }
for f in ptable.sfdisk blkid.txt esp.tar zfs-get-all.txt zpool-get-all.txt zpool-status.txt hostid.txt; do [ -s "$META/$f" ] || { echo "нет $META/$f"; exit 1; }; done
SER=$(lsblk -dno SERIAL "$DISK" | tr -d ' '); [ "$SER" = "$EXPECT_SERIAL" ] || { echo "ЗАЩИТА: $DISK имеет серийник '$SER', ожидался '$EXPECT_SERIAL' — не стираю"; exit 1; }
modprobe zfs; part(){ echo "${DISK}p$1"; }
# в live-образе установщика Ubuntu есть модуль ядра zfs, но НЕТ утилит (выяснено в лабе); нужна сеть (на реальном NAS — Ubuntu live с ZFS или сеть)
need=(); for c in zpool:zfsutils-linux mkfs.vfat:dosfstools efibootmgr:efibootmgr partprobe:parted sfdisk:fdisk; do command -v "${c%%:*}" >/dev/null || need+=("${c##*:}"); done
[ ${#need[@]} -eq 0 ] || { echo "ставлю пакеты: ${need[*]}"; DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${need[@]}" >/dev/null; }

step "1/9 hostid системы = исходный ($(cat "$META/hostid.txt")), пул tank (источник бэкапа) без монтирования"
zgenhostid -f "$(cat "$META/hostid.txt")"
zpool list tank >/dev/null 2>&1 || zpool import -f -N tank
for P in rpool bpool; do zfs list -t snapshot "tank/os-backup/$P@$TAG" >/dev/null || { echo "нет снапшота tank/os-backup/$P@$TAG"; exit 1; }; done
zpool status -x tank

step "2/9 разметка $DISK из ptable.sfdisk (СТИРАЕТ диск)"
umount -R "$ALT" 2>/dev/null || true; for p in rpool bpool; do zpool export $p 2>/dev/null || true; done
swapoff -a 2>/dev/null || true
# точка монтирования альтернативного корня должна быть пустой: удаляем ТОЛЬКО пустые каталоги (не rm -rf: вдруг там что-то смонтировано)
find "$ALT" -mindepth 1 -depth -type d -empty -delete 2>/dev/null || true
[ -z "$(ls -A "$ALT" 2>/dev/null)" ] || { echo "$ALT не пуст (остатки или смонтировано): проверьте findmnt -R $ALT"; exit 1; }
for x in "$DISK"p*; do [ -e "$x" ] && wipefs -a "$x" >/dev/null 2>&1 || true; done
wipefs -a "$DISK" >/dev/null; dd if=/dev/zero of="$DISK" bs=1M count=8 status=none
sfdisk --force "$DISK" < "$META/ptable.sfdisk" >/dev/null; partprobe "$DISK"; udevadm settle; sleep 2
lsblk -o NAME,SIZE,PARTTYPENAME "$DISK"

step "3/9 ESP (UUID из blkid.txt) + swap, содержимое ESP из esp.tar"
ESPUUID=$(awk -v d="$(part 1):" '$1==d {for(i=2;i<=NF;i++) if($i ~ /^UUID=/){gsub(/UUID=|"/,"",$i); gsub(/-/,"",$i); print $i}}' "$META/blkid.txt")
mkfs.vfat -F 32 -i "$ESPUUID" "$(part 1)" >/dev/null
SWUUID=$(awk '/TYPE="swap"/ {for(i=2;i<=NF;i++) if($i ~ /^UUID=/){gsub(/UUID=|"/,"",$i); print $i}}' "$META/blkid.txt")
[ -n "$SWUUID" ] && SWP=$(awk '/TYPE="swap"/ {sub(":","",$1); print $1}' "$META/blkid.txt") && mkswap -U "$SWUUID" "$SWP" >/dev/null && echo "swap $SWP uuid=$SWUUID"

step "4/9 создание пулов bpool и rpool со свойствами из бэкапа (zpool-get-all.txt / zfs-get-all.txt)"
vdev(){ awk -v P="$1" '/^  pool: /{cur=$2} /^\t  [^ ]/ && cur==P && !d {print $1; d=1}' "$META/zpool-status.txt"; }
poolo(){ awk -F'\t' -v p="$1" '$1==p && $4=="local" && $2!~/^feature@/ && $2!~/^(bootfs|cachefile|altroot|comment|guid|load_guid|version)$/ {printf "-o %s=%s\n",$2,$3}' "$META/zpool-get-all.txt"; }
feats(){ awk -F'\t' -v p="$1" '$1==p && $2~/^feature@/ && $3!="disabled" {printf "-o %s=enabled\n",$2}' "$META/zpool-get-all.txt"; }   # ровно тот же набор фич (у bpool он урезан под GRUB)
roots(){ awk -F'\t' -v p="$1" '$1==p && ($4=="local" || ($4=="-" && $2~/^(normalization|utf8only|casesensitive)$/)) {printf "-O %s=%s\n",$2,$3}' "$META/zfs-get-all.txt"; }
for P in rpool bpool; do   # rpool первым: корень / создаётся пустым, /boot — внутри него
  V=$(vdev $P); N=${V##*-part}; DEV=$(part "$N"); [ -b "$DEV" ] || { echo "нет раздела $DEV для $P (vdev в бэкапе: $V)"; exit 1; }
  mapfile -t PO < <(poolo $P); mapfile -t FO < <(feats $P); mapfile -t RO < <(roots $P)
  ARGS=(-d); for x in "${PO[@]}" "${FO[@]}" "${RO[@]}"; do ARGS+=($x); done
  echo "  $P на $DEV (фич: ${#FO[@]}): ${PO[*]} ${RO[*]}"
  zpool create -f -R "$ALT" "${ARGS[@]}" "$P" "$DEV"
done

step "5/9 приём данных: zfs send -R tank/os-backup/<пул>@$TAG | zfs receive -F -u"
for P in bpool rpool; do zfs send -R "tank/os-backup/$P@$TAG" | zfs receive -F -u "$P"; done
zpool export tank   # источник больше не нужен; на реальном NAS tank потом импортируется как обычно
# чистое состояние без монтирований: иначе каждый zfs set mountpoint сам монтирует ставшие монтируемыми датасеты, и порядок ломается
zpool export rpool bpool; zpool import -N -R "$ALT" rpool; zpool import -N -R "$ALT" bpool

step "6/9 возврат mountpoint/canmount (при приёме они были исключены) + ПРОВЕРКА итоговых значений по метаданным"
# Урок лабы: обычный `zfs set mountpoint` монтирует/перемонтирует ставшие монтируемыми датасеты (дети садятся по унаследованному пути, корень их накрывает,
# и их уже нельзя размонтировать: "no such pool or dataset"). Поэтому `zfs set -u`, а монтирование — потом одним `zfs mount -a` в порядке mountpoint.
# Файл zfs-get-all.txt перечисляет родителей раньше детей; здесь только добавляем «rpool раньше bpool» (устойчивая сортировка).
awk -F'\t' '($2=="mountpoint"||$2=="canmount") && ($4=="local"||$4=="received") {k=($1 ~ /^rpool/)?0:1; print k"\t"$1"\t"$2"\t"$3}' "$META/zfs-get-all.txt" | sort -s -t$'\t' -k1,1n | cut -f2- > /tmp/want-props.tsv
while IFS=$'\t' read -r ds prop val; do
  zfs list -H "$ds" >/dev/null 2>&1 || continue
  zfs set -u "$prop=$val" "$ds" || echo "  WARN: zfs set -u $prop=$val $ds не прошёл"   # -u: без монтирования/перемонтирования (иначе дети монтируются по унаследованному пути и корень их накрывает)
done < /tmp/want-props.tsv
# с altroot zfs get показывает путь с префиксом $ALT (для "/" — сам $ALT); none/legacy без изменений
want(){ case "$1:$2" in mountpoint:/) echo "$ALT";; mountpoint:/*) echo "$ALT$2";; *) echo "$2";; esac; }
bad=0; while IFS=$'\t' read -r ds prop val; do
  zfs list -H "$ds" >/dev/null 2>&1 || continue
  got=$(zfs get -H -o value "$prop" "$ds"); exp=$(want "$prop" "$val")
  [ "$got" = "$exp" ] || { echo "  РАСХОЖДЕНИЕ $ds $prop: надо '$exp', есть '$got'"; bad=$((bad+1)); }
done < /tmp/want-props.tsv
[ "$bad" = 0 ] || { echo "свойств не совпало: $bad"; exit 1; }; echo "  все $(wc -l < /tmp/want-props.tsv) свойств mountpoint/canmount совпали с исходными"
for P in rpool bpool; do b=$(awk -F'\t' -v p="$P" '$1==p && $2=="bootfs" && $4=="local" {print $3}' "$META/zpool-get-all.txt"); [ -n "$b" ] && zpool set bootfs="$b" "$P" && echo "  bootfs $P=$b" || true; done

step "7/9 монтирование в $ALT (zfs mount -a: сначала корень, потом /boot по порядку mountpoint), ESP"
zfs mount -a
mountpoint -q "$ALT" || { echo "корень не смонтирован в $ALT"; zfs list -o name,mountpoint,canmount,mounted -r rpool | head; exit 1; }
mountpoint -q "$ALT/boot" || { echo "/boot (bpool) не смонтирован"; zfs list -o name,mountpoint,canmount,mounted -r bpool; exit 1; }
mkdir -p "$ALT/boot/efi"; mount "$(part 1)" "$ALT/boot/efi"; tar -xpf "$META/esp.tar" -C "$ALT/boot/efi"
cp -a /etc/hostid "$ALT/etc/hostid"
zfs list -o name,mountpoint,mounted -r rpool bpool | head -14

step "8/9 chroot: initramfs, grub-install (новый GUID bpool!), update-grub, запись в EFI NVRAM"
for d in dev dev/pts proc sys run; do mount --rbind "/$d" "$ALT/$d"; mount --make-rslave "$ALT/$d"; done
chroot "$ALT" /usr/bin/env ZPOOL_VDEV_NAME_PATH=YES bash -c '
  set -e
  update-initramfs -u -k all 2>&1 | tail -2
  # Урок лабы: пулы созданы с altroot -> cachefile=none -> /etc/zfs/zpool.cache пуст -> bpool после загрузки НЕ импортируется (/boot пустой каталог на rpool!).
  # zfs-import-scan.service запускается только при пустом кэше и импортирует всё по сканированию (проверено: bpool, rpool, tank импортируются сами).
  systemctl enable zfs-import-scan.service 2>&1 | tail -1
  grub-install --target=x86_64-efi --efi-directory=/boot/efi --bootloader-id=ubuntu --recheck --no-floppy 2>&1 | tail -3
  update-grub 2>&1 | tail -4
'
efibootmgr -v | head -8 || true

step "9/9 размонтирование и export, готово к загрузке с NVMe"
# сначала bind-монтирования chroot (рекурсивно, при необходимости lazy), потом ESP, потом датасеты; иначе export: "pool is busy"
for d in run sys proc dev; do umount -R "$ALT/$d" 2>/dev/null || umount -Rl "$ALT/$d" 2>/dev/null || true; done
umount "$ALT/boot/efi" 2>/dev/null || true; zfs unmount -a; sync
# export может ответить "pool is busy": службы live-окружения (udevd, logind…), перезапущенные apt'ом, держат КОПИИ монтирований в своих mount-namespace.
# Не страшно: hostid системы = hostid пула, при загрузке пул импортируется без -f. Просто выключайте live-окружение после sync.
for P in rpool bpool; do zpool export "$P" 2>/dev/null || echo "WARN: $P не экспортирован (держат mount-namespace служб live) — ок при совпадающем hostid"; done; zpool list 2>&1 | head -3
step "восстановление завершено: sync, выключите live-окружение и загрузитесь с NVMe"
cat <<NOTE
После первой загрузки восстановленной системы:
  1) zpool import -f tank (если не подхватился; пул последним использовал другой hostid) && zfs set mountpoint=/tank tank   # откат шага Talos
  2) zpool set cachefile=/etc/zfs/zpool.cache rpool bpool tank && update-initramfs -u -k all                      # обычный кэш вместо scan-сервиса
  3) НЕ делать zpool upgrade (фичи tank должны остаться как есть)
NOTE
