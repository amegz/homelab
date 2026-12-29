#!/bin/bash
# Запуск утилит ZFS (zpool, zfs, smartctl, sh) в toolbox на ноде nas. Только прод.
#   apps/zfs-tools/zt.sh zpool status            apps/zfs-tools/zt.sh zfs list -t snapshot
#   apps/zfs-tools/zt.sh smartctl -a /dev/sdc    apps/zfs-tools/zt.sh sh                      (интерактивно)
#   apps/zfs-tools/zt.sh mc /tank              файловый менеджер (tank смонтирован на ЗАПИСЬ в /tank); ncdu /tank — занятое место
#   apps/zfs-tools/zt.sh down                    погасить toolbox (replicas=0)
# Toolbox обычно уже работает; если погашен (down) — поднимается сам (20–60 с: образы, зависимости). zpool/zfs — через предохранители (см. scripts/zpool, scripts/zfs).
LAB=0
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
[ $# -ge 1 ] || { sed -n '2,7p' "$0"; exit 1; }
K=(kubectl -n zfs-tools)
if [ "$1" = down ]; then "${K[@]}" scale deploy/zfs-toolbox --replicas=0; exit; fi
if [ "$("${K[@]}" get deploy zfs-toolbox -o jsonpath='{.status.readyReplicas}')" != 1 ]; then
  step "поднимаю toolbox"; "${K[@]}" scale deploy/zfs-toolbox --replicas=1 >/dev/null
  "${K[@]}" rollout status deploy/zfs-toolbox --timeout=300s
  # под Ready сразу (проб нет): ждём окончания install-deps (появление zpool в PATH не показатель) — проверка /dev/zfs и smartctl
  for _ in $(seq 60); do "${K[@]}" exec deploy/zfs-toolbox -- sh -c 'apk info -e smartmontools mc ncdu >/dev/null 2>&1 && [ -c /dev/zfs ]' 2>/dev/null && break; sleep 2; done
fi
T=-i; [ -t 0 ] && T=-it
# kubectl exec не передаёт TERM из терминала: для mc/ncdu пробрасываем явно
[ "$T" = -it ] && exec "${K[@]}" exec $T deploy/zfs-toolbox -- env TERM="${TERM:-xterm}" "$@"
exec "${K[@]}" exec $T deploy/zfs-toolbox -- "$@"
