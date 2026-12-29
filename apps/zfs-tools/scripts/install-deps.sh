#!/bin/sh
# Точка входа каждого контейнера: ставит зависимости утилит ZFS в alpine (libblkid, libuuid; smartmontools — для температур/SMART).
# Нужен выход в интернет на зеркало alpine; Job'ы при неудаче перезапускаются (backoffLimit).
. /scripts/env.sh
[ -x "$ZFS_BIN/zpool" ] || { echo "нет $ZFS_BIN/zpool: image volume /ext (ghcr.io/siderolabs/zfs) не смонтирован" >&2; exit 1; }
n=0
# EXTRA_PKGS — необязательные пакеты (только toolbox: mc, ncdu); пусто — ставятся одни зависимости ZFS.
PKGS="libblkid libuuid smartmontools $EXTRA_PKGS"
until apk info -e $PKGS >/dev/null 2>&1 || apk add --no-cache -q $PKGS; do
  n=$((n+1))
  [ "$n" -ge 6 ] && { echo "apk не смог поставить зависимости (нет доступа к зеркалу alpine?)" >&2; exit 1; }
  echo "apk: попытка $n не удалась, повтор через 15 с" >&2; sleep 15
done
[ -c /dev/zfs ] || { echo "нет /dev/zfs: под должен быть privileged на ноде с модулем ZFS" >&2; exit 1; }
