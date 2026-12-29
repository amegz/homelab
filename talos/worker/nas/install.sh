#!/bin/bash
# Домашний NAS: Ubuntu (на том же NVMe) -> Talos worker прод-кластера.  Сейчас — лабораторная репетиция (nas-lab, см. lab/nas/).
#   talos/worker/nas/install.sh [файл параметров]        по умолчанию nas-lab.env
# PHASE=prepare : конфиг (секреты прод, patch, validate), проверка изоляции, `zpool export` пулов, kexec в maintenance-режим Talos
#                 (образ БЕЗ zfs, как на проде), показ дисков -> СТОП. Диск не тронут. Откат: перезагрузка ВМки/NAS и `zpool import tank`.
# PHASE=config  : только шаги 1 (конфиг + validate), ничего не трогает.
# PHASE=apply   : применить уже собранный конфиг к ЖИВОЙ ноде (talosctl apply-config, без kexec/стирания диска; `DRY=1` — только diff).
# PHASE=install : apply-config (стирает диск по селектору N_DISK_MATCH, ставит образ с zfs), ожидание, проверки расширения.
# Прод-секреты и вывод — talos/secrets-prod.yaml, talos/_out-prod/ (в git не идёт).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../../.."; cd "$ROOT/talos"
ENVF="${1:-$HERE/nas-lab.env}"; PHASE="${PHASE:-prepare}"
export LAB=0 OUT=_out-prod; . "$ROOT/lib/common.sh"
set -a; . "$ENVF"; set +a
NODE="${N_FQDN%%.*}"; V6="${N_V6%/*}"; export N_V6_HOST="$V6"; CFG="$OUT_NAME/$NODE.yaml"
export TALOSCONFIG="$PWD/$OUT_NAME/talosconfig"
NAS_HOST="${NAS_HOST:-nas.example.com}"       # хост с qemu лабы (для изоляции и поиска IPv4 по MAC)
N_NEIGH_HOST="${N_NEIGH_HOST-$NAS_HOST}"   # где смотреть таблицу соседей; пусто = нигде (реальный NAS: после kexec хоста нет)

eui64() {   # SLAAC-адрес по EUI-64: префикс /64 из N_V6 + MAC (maintenance-режим Talos берёт его сам)
  python3 -I -c 'import ipaddress,sys
net=ipaddress.ip_interface(sys.argv[1]).network; m=bytearray(int(x,16) for x in sys.argv[2].split(":")); m[0]^=2
iid=bytes(m[:3])+b"\xff\xfe"+bytes(m[3:]); print(ipaddress.ip_address(int(net.network_address)|int.from_bytes(iid,"big")))' "$N_V6" "$N_MAC"
}
find_ip() {   # IPv4 maintenance-режима по MAC в таблице соседей (лаба: ВМка и NAS в одном L2)
  [ -n "$N_NEIGH_HOST" ] || return 0
  ssh -o BatchMode=yes "$N_NEIGH_HOST" "ip -4 neigh show dev br0" 2>/dev/null | grep -i "${N_MAC}" | grep -vE 'FAILED|INCOMPLETE' | awk '{print $1}' | head -1
}

if [ "$PHASE" = prepare ] || [ "$PHASE" = config ]; then
step "1/5 конфиг $NODE (endpoint https://$KUBE_FQDN:6443, секреты secrets-prod.yaml)"
mkdir -p "$OUT_NAME/rendered"
# IPv4: статикой при заданном N_V4 (+N_GW_V4), иначе DHCP (лаба). ARC: N_ARC_MAX (байты) -> machine.sysfs, применяется и на живой ноде без перезагрузки
if [ -n "${N_V4:-}" ]; then N_V4_ADDRS="  - address: ${N_V4}"; N_V4_ROUTES="  - gateway: ${N_GW_V4:?нужен N_GW_V4}"; else N_V4_ADDRS=""; N_V4_ROUTES=""; fi
if [ -n "${N_ARC_MAX:-}" ]; then N_SYSFS=$'  sysfs:\n    module.zfs.parameters.zfs_arc_max: "'"$N_ARC_MAX"'"'; else N_SYSFS=""; fi
export N_V4_ADDRS N_V4_ROUTES N_SYSFS
envsubst '$NAS_SCHEMATIC_ID $TALOS_VERSION $N_DISK_MATCH $N_MAC $N_V6 $N_V6_HOST $N_LAN_V4 $N_GW_V6 $N_FQDN $N_LOCATION $N_ROLE $N_V4_ADDRS $N_V4_ROUTES $N_SYSFS' \
  < "$HERE/10-nas.yaml.tmpl" > "$OUT_NAME/rendered/10-nas-$NODE.yaml"
if grep -n '\${' "$OUT_NAME/rendered/10-nas-$NODE.yaml"; then echo "нерасшифрованные переменные"; exit 1; fi
talosctl gen config --with-secrets secrets-prod.yaml homelab "https://$KUBE_FQDN:6443" --kubernetes-version "$K8S_VERSION" \
  --with-docs=false --with-examples=false --output-types worker --output "$OUT_NAME/worker.yaml" --force >/dev/null
PATCHES=(--patch @"$HERE/../00-reset.yaml" --patch @"$OUT_NAME/rendered/10-nas-$NODE.yaml")
[ -n "${N_V4:-}" ] || PATCHES+=(--patch @"$HERE/11-dhcp4.yaml")
if [ "${N_ISOLATED:-0}" = 1 ]; then
  # лаба изолирована: не регистрироваться под прод-ID кластера в discovery-сервисе (в 1.14 это отдельный документ)
  printf 'apiVersion: v1alpha1\nkind: DiscoveryServiceConfig\nname: default\n$patch: delete\n' > "$OUT_NAME/rendered/15-isolated.yaml"
  PATCHES+=(--patch @"$OUT_NAME/rendered/15-isolated.yaml")
fi
talosctl machineconfig patch "$OUT_NAME/worker.yaml" "${PATCHES[@]}" --output "$CFG"
talosctl validate --config "$CFG" --mode metal
echo "   конфиг: talos/$CFG"
[ "$PHASE" = config ] && exit 0

step "2/5 изоляция от прод-кластера"
if [ "${N_ISOLATED:-0}" = 1 ]; then
  ssh -o BatchMode=yes "$NAS_HOST" "sudo nft list table bridge nlab_isolate" >/dev/null 2>&1 \
    || { echo "ИЗОЛЯЦИИ НЕТ: на $NAS_HOST выполните sudo /tank/VMs/lab/isolate.sh on"; exit 1; }
  echo "   nft bridge/nlab_isolate на месте, discovery в конфиге выключен"
else echo "   N_ISOLATED=0: нода вступит в прод-кластер сразу после apply-config"; fi

step "3/5 на Ubuntu: адрес, export пулов, kexec в Talos (образ из cluster.env БЕЗ zfs)"
UB4=$($N_SSH "ip -4 -o addr show dev ${N_UB_IF:-eth0} scope global" | awk '{print $4}' | cut -d/ -f1 | head -1)
echo "   IPv4 Ubuntu (${N_UB_IF:-eth0}): $UB4"
if [ "${N_CHECK_NO_QEMU:-0}" = 1 ]; then   # реальный NAS: ВМки (m-old, nas-lab) держат файлы на tank -> export не пройдёт
  $N_SSH "pgrep -f '[q]emu-system' >/dev/null" && { echo "на NAS запущен qemu: остановите ВМки штатно (ACPI) и повторите"; exit 1; } || echo "   qemu не запущен"
fi
for S in ${N_STOP_SERVICES:-}; do $N_SSH "sudo systemctl stop $S && echo '   остановлен $S'"; done
if [ -n "${N_TANK_PROPS:-}" ]; then
  # `zfs set -u`: свойство меняется БЕЗ перемонтирования; на Ubuntu пул тут же экспортируется, Talos смонтирует сразу по новому пути (без доп. перезагрузки, как в лабе)
  case " $N_TANK_PROPS " in *" mountpoint="*)
    CH=$($N_SSH "zfs get -r -H -s local -o name,value mountpoint tank" | awk -F'\t' '$1!="tank" && $2!="none" && $2!="legacy"')
    [ -z "$CH" ] || { echo "у дочерних датасетов tank свой mountpoint (менять нельзя вслепую):"; echo "$CH"; exit 1; } ;; esac
  for pr in $N_TANK_PROPS; do $N_SSH "sudo zfs set -u $pr tank && echo '   tank: $pr'"; done
fi
for P in ${N_EXPORT_POOLS:-}; do
  $N_SSH "sudo zpool list $P >/dev/null 2>&1 && sudo zpool export $P && echo '   экспортирован пул $P' || echo '   пул $P не импортирован — пропуск'"
done
$N_SSH "sudo env SCHEMATIC_ID=$SCHEMATIC_ID TALOS_VERSION=$TALOS_VERSION CONSOLE='console=ttyS0 console=tty0' IP_ARGS='ip=:::::eth0:dhcp' bash -s" < "$HERE/../../kexec.sh"

step "4/5 ждём maintenance API (до 5 минут); диск не тронут, apply-config не выполнялся"
API=""; for _ in $(seq 1 100); do
  for c in "$(eui64)" "$UB4" "$(find_ip)"; do
    [ -n "$c" ] && talosctl get disks -n "$c" -e "$c" --insecure >/dev/null 2>&1 && { API="$c"; break 2; }
  done; sleep 3; done
[ -n "$API" ] || { echo "maintenance API не отвечает; смотрите serial.log/VNC лабы"; exit 1; }
echo "   maintenance API: $API"; echo "$API" > "$OUT_NAME/rendered/nas-maintenance-ip"

step "5/5 что увидит установщик"
talosctl get disks -n "$API" -e "$API" --insecure 2>/dev/null | grep -vE "loop|sr0"
if [ -n "${N_DISK_SERIAL:-}" ]; then   # wipe:true стирает диск по селектору -> ровно один NVMe с ожидаемым серийником, иначе СТОП
  CNT=$(talosctl get disks -n "$API" -e "$API" --insecure -o yaml 2>/dev/null | python3 -I -c '
import sys,yaml
print(sum(1 for d in yaml.safe_load_all(sys.stdin) if d and d.get("spec",{}).get("serial")==sys.argv[1] and d["spec"].get("dev_path","").startswith("/dev/nvme")))' "$N_DISK_SERIAL")
  [ "$CNT" = 1 ] || { echo "ЗАЩИТА: NVMe с серийником $N_DISK_SERIAL найдено $CNT (нужен ровно 1) — install НЕ запускать"; exit 1; }
  echo "   ЗАЩИТА ок: ровно один NVMe с серийником $N_DISK_SERIAL"
fi
echo "   --- поля диска, подходящего под селектор ($N_DISK_MATCH):"
talosctl get disks -n "$API" -e "$API" --insecure -o yaml 2>/dev/null | python3 -I -c '
import sys,yaml
for d in yaml.safe_load_all(sys.stdin):
    if d and d.get("spec",{}).get("dev_path","").startswith("/dev/nvme"): print("  ",d["metadata"]["id"],{k:d["spec"].get(k) for k in ("model","serial","transport","size","rotational","dev_path")})
' 2>/dev/null || talosctl get disks -n "$API" -e "$API" --insecure -o yaml 2>/dev/null | grep -E "id:|serial|model|transport|dev_path" | head -40
talosctl get links -n "$API" -e "$API" --insecure 2>/dev/null | grep -E " ether " | grep -vE "bond|dummy" | awk '{print "   link:",$4,"mac="$9,$11}'
talosctl get addresses -n "$API" -e "$API" --insecure 2>/dev/null | grep AddressStatus | grep -vE "fe80| lo" | awk '{print "   адрес:",$4}'
step "СТОП перед необратимым шагом. Следующее — apply-config: СТИРАЕТ диск по селектору. Откат сейчас: перезагрузка ВМки (Ubuntu цела) и zpool import tank."
echo "Продолжить:  PHASE=install $0 $ENVF"; exit 0
fi

# ---- PHASE=apply: живая нода ----
if [ "$PHASE" = apply ]; then
  [ "${DRY:-0}" = 1 ] && MODE=(--dry-run) || MODE=()
  talosctl apply-config -n "$V6" -e "$V6" --file "$CFG" "${MODE[@]}"; exit 0
fi
# ---- PHASE=install ----
API="${API:-$(cat "$OUT_NAME/rendered/nas-maintenance-ip")}"
step "1/3 apply-config на $API (API maintenance открыт без аутентификации; конфиг применяется сразу)"
talosctl apply-config --insecure -n "$API" -e "$API" --file "$CFG"
step "2/3 установка на диск и перезагрузка; ждём аутентифицированный API на $V6 (до 10 минут)"
sleep 30; ok=0
for _ in $(seq 1 120); do talosctl version -n "$V6" -e "$V6" >/dev/null 2>&1 && { ok=1; break; }; sleep 5; done
[ "$ok" = 1 ] || { echo "API не поднялся на $V6 за 10 минут (смотрите serial.log/VNC; возможно адрес на DHCP: $API)"; exit 1; }
step "3/3 проверки"
talosctl version -n "$V6" -e "$V6" | sed -n '/Server/,$p' | head -6
talosctl get extensions -n "$V6" -e "$V6"
talosctl get disks -n "$V6" -e "$V6" | grep -vE "loop|sr0"
talosctl dmesg -n "$V6" -e "$V6" 2>/dev/null | grep -iE "zfs|zpool|spl" | tail -8 || true
step "готово: Talos на диске. Дальше — фаза 4 (ZFS), нода пока изолирована от кластера"
