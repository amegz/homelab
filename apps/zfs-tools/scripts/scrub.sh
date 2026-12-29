#!/bin/sh
# Scrub tank с контролем температуры дисков (они и без нагрузки 64–70 °C, макс. 78–82): при T_PAUSE и выше — пауза (zpool scrub -p), при T_RESUME и ниже — продолжение.
# Ждёт конца scrub (около 14 ч), печатает итог; ошибки/исправления -> код 1. Сам scrub идёт в ядре: если Job убит, scrub продолжается (смотреть: zt.sh zpool status).
# Температура — максимум SMART-атрибутов 190/194 по всем /dev/sd?.
set -eu
. /scripts/env.sh
POOL=tank; T_PAUSE=75; T_RESUME=68
temp_max() {
  t=$(for d in /dev/sd?; do [ -b "$d" ] || continue
        smartctl -A "$d" 2>/dev/null | awk '$2=="Temperature_Celsius"||$2=="Airflow_Temperature_Cel"||$2=="Temperature_Case" {print $10+0}'
      done | sort -n | tail -1)
  echo "${t:-0}"
}
st=$(zpool status "$POOL")
case "$st" in
  *"scrub in progress"*) echo "scrub уже идёт — слежу" ;;
  *) echo "запускаю scrub $POOL (температура сейчас: $(temp_max) °C)"; zpool scrub "$POOL" ;;   # и для paused: scrub без ключей продолжает
esac
paused_by_me=0; tick=0
while :; do
  st=$(zpool status "$POOL")
  t=$(temp_max)
  case "$st" in
    *"scrub in progress"*)
      if [ "$t" -ge "$T_PAUSE" ]; then echo "$(date -u +%H:%M:%SZ) диски $t °C >= $T_PAUSE — пауза scrub"; zpool scrub -p "$POOL"; paused_by_me=1; fi ;;
    *"scrub paused"*)
      if [ "$paused_by_me" = 1 ] && [ "$t" -le "$T_RESUME" ]; then echo "$(date -u +%H:%M:%SZ) диски $t °C <= $T_RESUME — продолжаю scrub"; zpool scrub "$POOL"; paused_by_me=0; fi ;;
    *) break ;;
  esac
  if [ $((tick % 10)) = 0 ]; then
    echo "$(date -u +%H:%M:%SZ) диски $t °C: $(echo "$st" | grep -E 'scanned|repaired|to go' | tr -s ' ' | tr '\n' ';')"
  fi
  tick=$((tick+1)); sleep 60
done
zpool status -v "$POOL"
echo "$st" | grep -q "scrub repaired 0B in .* with 0 errors" || { echo "scrub завершился НЕ чисто (или отменён) — смотреть вывод выше" >&2; exit 1; }
echo "scrub чистый"
