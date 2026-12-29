#!/bin/bash
# ВНУТРИ nas-lab, под root. Наполняет /tank тестовыми данными, похожими по «видам» на реальные (владельцы, xattr, ACL, sparse, reflink,
# много мелких файлов, большие файлы) и пишет манифест контрольных сумм /tank/MANIFEST.sha256 для проверки после импорта в Talos.
set -euo pipefail
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq attr >/dev/null   # setfattr
cd /tank
mkdir -p Photo Video Music Books VMs backups exchange misc
# владельцы как на реальном NAS: основной пользователь, второй пользователь, служебный
chown 1000:1000 Photo Music Books; chown 1001:1001 Video exchange; chown 0:0 VMs backups misc
chmod 2775 exchange

chown 65534:65534 misc   # nobody, как у части реальных файлов
# большие файлы (случайные, несжимаемые) и мелочь
dd if=/dev/urandom of=Video/big1.bin bs=1M count=400 status=none
dd if=/dev/urandom of=VMs/disk.img   bs=1M count=300 status=none
for i in $(seq 1 1500); do head -c $(( (RANDOM % 900 + 4) * 1024 )) /dev/urandom > "Photo/img_$i.jpg"; done
for i in $(seq 1 200); do printf 'track %s\n' "$i" > "Music/t$i.txt"; done
chown -R 1000:1000 Photo Music; chown 1001:1001 Video/big1.bin

# sparse-файл и reflink (block_cloning active, как на реальном; на 2.2.x может быть выключен параметром модуля)
truncate -s 1G VMs/sparse.img; echo "head" | dd of=VMs/sparse.img conv=notrunc status=none
[ -w /sys/module/zfs/parameters/zfs_bclone_enabled ] && echo 1 > /sys/module/zfs/parameters/zfs_bclone_enabled || true
cp --reflink=always Video/big1.bin Video/big1-clone.bin 2>/dev/null && echo "reflink: ok" || echo "reflink: не удался (block_cloning не используется)"

# xattr, спецсимволы в именах, симлинк
echo data > Books/book.txt; setfattr -n user.comment -v "проверка xattr" Books/book.txt
# ACL не используем: на реальном tank acltype=off
echo x > "Books/имя с пробелом и ё.txt"; ln -sf ../Books/book.txt Music/link-to-book

sync; sleep 6   # дать транзакции закрыться (block_cloning станет active)
find . -type f ! -name MANIFEST.sha256 -print0 | sort -z | xargs -0 sha256sum > /tank/MANIFEST.sha256
find . -printf '%u:%g %m %p\n' | sort -k3 > /tank/MANIFEST.meta   # владелец/права для сверки
sync; zpool list tank; zfs list tank; wc -l /tank/MANIFEST.sha256
