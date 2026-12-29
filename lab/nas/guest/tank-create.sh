#!/bin/bash
# ВНУТРИ nas-lab, под root. Создаёт пул `tank` (raidz1 из 8 SATA-дисков) с ТЕМ ЖЕ набором feature flags, что у реального tank
# (снято с NAS 25.10.2026: zpool get all tank | grep feature@). `-d` = все фичи выключены, затем включаем ровно этот список;
# фичи 2.3+ (raidz_expansion, fast_dedup, longname...) НЕ включены -> пул импортируется любым OpenZFS >= 2.2.
set -euo pipefail
FEATURES="async_destroy empty_bpobj lz4_compress multi_vdev_crash_dump spacemap_histogram enabled_txg hole_birth extensible_dataset
embedded_data bookmarks filesystem_limits large_blocks large_dnode sha512 skein edonr userobj_accounting encryption project_quota
device_removal obsolete_counts zpool_checkpoint spacemap_v2 allocation_classes resilver_defer bookmark_v2 redaction_bookmarks
redacted_datasets bookmark_written log_spacemap livelist device_rebuild zstd_compress draid zilsaxattr head_errlog blake3
block_cloning vdev_zaps_v2"
OPTS=()
for f in $FEATURES; do OPTS+=(-o "feature@$f=enabled"); done

DISKS=(); for i in 1 2 3 4 5 6 7 8; do DISKS+=("/dev/disk/by-id/wwn-0x5000cca098000$i$i$i"); done
for d in "${DISKS[@]}"; do [ -e "$d" ] || { echo "нет диска $d (ВМка запущена в режиме disk?)"; exit 1; }; done
zpool list tank >/dev/null 2>&1 && { echo "пул tank уже есть"; exit 1; }

zpool create -f -d -o ashift=12 -o autoexpand=on "${OPTS[@]}" \
  -O compression=on -O atime=on -O mountpoint=/tank tank raidz1 "${DISKS[@]}"
zpool status tank; zpool list tank
echo "--- feature flags:"; zpool get all tank | grep -c 'feature@' | xargs echo "всего фич:"
