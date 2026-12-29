#!/bin/sh
# Еженедельный снимок tank@auto-<UTC-время>; хранится KEEP последних auto-снимков (по умолчанию 2: гарантированно 1–2 недели на то, чтобы заметить пропажу).
# Чужие снимки (ручные, без префикса auto-) не трогаем. Снимок — не бэкап: при отказе дисков он не поможет.
# Место: снимки держат удалённые/перезаписанные блоки. Меньше MIN_FREE_GIB свободных — Job падает (и ничего не удаляет).
set -eu
. /scripts/env.sh
POOL=tank; KEEP=2; MIN_FREE_GIB=300
rc=0
health=$(zpool list -H -o health "$POOL")
[ "$health" = ONLINE ] || { echo "ВНИМАНИЕ: пул $POOL в состоянии $health (снимок всё равно делаю, Job завершится с ошибкой)" >&2; rc=1; }
free=$(zpool list -Hp -o free "$POOL")
[ "$free" -ge $((MIN_FREE_GIB*1024*1024*1024)) ] || { echo "свободно меньше $MIN_FREE_GIB ГиБ ($free байт) — снимок не делаю" >&2; exit 1; }
snap="$POOL@auto-$(date -u +%Y%m%d-%H%M)Z"
zfs snapshot "$snap"
echo "создан $snap"
zfs list -H -t snapshot -d 1 -o name -S creation "$POOL" | grep "^$POOL@auto-" | tail -n +$((KEEP+1)) | while read -r old; do
  echo "удаляю старый $old"; zfs destroy "$old"
done
zfs list -t snapshot -d 1 -o name,creation,used,refer "$POOL"
zpool list -o name,size,alloc,free,cap,health "$POOL"
exit $rc
