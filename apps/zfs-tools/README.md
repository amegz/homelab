# Утилиты ZFS

**Компоненты:** toolbox (`zpool`, `zfs`, `smartctl`, `mc`, `ncdu`), zfs_exporter, CronJob снимков и scrub.

**Устройство**
- Нода `nas`, namespace `zfs-tools`, privileged-поды.
- Образ alpine; бинарники ZFS берутся из образа расширения `siderolabs/zfs` (image volume) той же версии, что модуль ядра (`ZFS_EXT_VERSION`).
- `tank` смонтирован на запись только в toolbox (`/tank`).

**Использование**
```
apps/zfs-tools/zt.sh zpool status
apps/zfs-tools/zt.sh zfs list -t snapshot
apps/zfs-tools/zt.sh mc /tank
apps/zfs-tools/zt.sh down
```

**Особенности**
- Обёртки `zpool`/`zfs` пропускают чтение, scrub, создание и удаление снимков; остальное — только с `ZFS_UNLOCK=yes`.
- `zfs-snapshot`: по воскресеньям в 03:00 UTC, хранятся 2 снимка `auto-`.
- `zfs-scrub`: по умолчанию приостановлен (`suspend: true`); ставит scrub на паузу при высокой температуре дисков.
