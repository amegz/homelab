#!/bin/bash
# Воркер «домашний NAS»: нода в maintenance-режиме Talos -> apply-config -> воркер кластера.
#   talos/worker/nas/install.sh [файл параметров]        по умолчанию nas.env
# PHASE=config  : только конфиг + validate, нода не нужна.
# PHASE=prepare (по умолчанию) : конфиг, показ дисков и сети ноды, проверка серийника диска -> стоп. API=<адрес в maintenance-режиме>.
# PHASE=install : apply-config (СТИРАЕТ диск по селектору N_DISK_MATCH), ожидание, проверки расширений. API=<тот же адрес>.
# PHASE=apply   : применить собранный конфиг к работающей ноде (`DRY=1` — только diff).
# Образ установщика содержит расширение zfs (NAS_SCHEMATIC_ID). Секреты — talos/secrets.yaml, вывод — talos/_out.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../../.."; cd "$ROOT/talos"
ENVF="${1:-$HERE/nas.env}"; PHASE="${PHASE:-prepare}"
. "$ROOT/lib/common.sh"
set -a; . "$ENVF"; set +a
NODE="${N_FQDN%%.*}"; V6="${N_V6%/*}"; export N_V6_HOST="$V6"; CFG="$OUTDIR/$NODE.yaml"
export TALOSCONFIG="$OUTDIR/talosconfig"

build_config() {
  step "конфиг $NODE (endpoint https://$KUBE_FQDN:6443, секреты secrets.yaml)"
  mkdir -p "$OUTDIR/rendered"
  # IPv4: статикой при заданном N_V4 (+N_GW_V4), иначе DHCP. ARC: N_ARC_MAX (байты) -> machine.sysfs, меняется и на живой ноде без перезагрузки
  if [ -n "${N_V4:-}" ]; then N_V4_ADDRS="  - address: ${N_V4}"; N_V4_ROUTES="  - gateway: ${N_GW_V4:?нужен N_GW_V4}"; else N_V4_ADDRS=""; N_V4_ROUTES=""; fi
  if [ -n "${N_ARC_MAX:-}" ]; then N_SYSFS=$'  sysfs:\n    module.zfs.parameters.zfs_arc_max: "'"$N_ARC_MAX"'"'; else N_SYSFS=""; fi
  export N_V4_ADDRS N_V4_ROUTES N_SYSFS
  envsubst '$NAS_SCHEMATIC_ID $TALOS_VERSION $N_DISK_MATCH $N_MAC $N_V6 $N_V6_HOST $N_LAN_V4 $N_GW_V6 $N_FQDN $N_LOCATION $N_ROLE $N_V4_ADDRS $N_V4_ROUTES $N_SYSFS' \
    < "$HERE/10-nas.yaml.tmpl" > "$OUTDIR/rendered/10-nas-$NODE.yaml"
  if grep -n '\${' "$OUTDIR/rendered/10-nas-$NODE.yaml"; then echo "нерасшифрованные переменные"; exit 1; fi
  talosctl gen config --with-secrets secrets.yaml homelab "https://$KUBE_FQDN:6443" --kubernetes-version "$K8S_VERSION" \
    --with-docs=false --with-examples=false --output-types worker --output "$OUTDIR/worker.yaml" --force >/dev/null
  PATCHES=(--patch @"$HERE/../00-reset.yaml" --patch @"$OUTDIR/rendered/10-nas-$NODE.yaml")
  [ -n "${N_V4:-}" ] || PATCHES+=(--patch @"$HERE/11-dhcp4.yaml")
  talosctl machineconfig patch "$OUTDIR/worker.yaml" "${PATCHES[@]}" --output "$CFG"
  talosctl validate --config "$CFG" --mode metal
  echo "   конфиг: $CFG"
}

# wipe: true стирает диск по селектору -> ровно один NVMe с ожидаемым серийником, иначе стоп
check_disk() {
  [ -n "${N_DISK_SERIAL:-}" ] || return 0
  local cnt
  cnt=$(talosctl get disks -n "$API" -e "$API" --insecure -o yaml | python3 -I -c '
import sys,yaml
print(sum(1 for d in yaml.safe_load_all(sys.stdin) if d and d.get("spec",{}).get("serial")==sys.argv[1] and d["spec"].get("dev_path","").startswith("/dev/nvme")))' "$N_DISK_SERIAL")
  [ "$cnt" = 1 ] || { echo "ЗАЩИТА: NVMe с серийником $N_DISK_SERIAL найдено $cnt (нужен ровно 1)"; exit 1; }
  echo "   ровно один NVMe с серийником $N_DISK_SERIAL"
}

case "$PHASE" in
config)
  build_config ;;
prepare)
  build_config
  : "${API:?API=<адрес ноды в maintenance-режиме>}"
  step "что увидит установщик (на ноде ничего не меняется)"
  talosctl get disks -n "$API" -e "$API" --insecure
  talosctl get links -n "$API" -e "$API" --insecure
  talosctl get addresses -n "$API" -e "$API" --insecure
  check_disk
  step "стоп перед apply-config (сотрёт диск по селектору $N_DISK_MATCH). Продолжить:  PHASE=install API=$API $0 $ENVF" ;;
apply)
  [ "$DRY" = 1 ] && MODE=(--dry-run) || MODE=()
  talosctl apply-config -n "$V6" -e "$V6" --file "$CFG" "${MODE[@]}" ;;
install)
  : "${API:?API=<адрес ноды в maintenance-режиме>}"
  check_disk
  step "1/3 apply-config на $API (API maintenance-режима открыт без аутентификации)"
  talosctl apply-config --insecure -n "$API" -e "$API" --file "$CFG"
  step "2/3 установка на диск и перезагрузка; ждём аутентифицированный API на $V6 (до 10 минут)"
  sleep 30; ok=0
  for _ in $(seq 1 120); do talosctl version -n "$V6" -e "$V6" >/dev/null 2>&1 && { ok=1; break; }; sleep 5; done
  [ "$ok" = 1 ] || { echo "API не поднялся на $V6 за 10 минут (проверьте консоль ноды)"; exit 1; }
  step "3/3 проверки"
  talosctl version -n "$V6" -e "$V6"
  talosctl get extensions -n "$V6" -e "$V6"
  talosctl get disks -n "$V6" -e "$V6"
  talosctl dmesg -n "$V6" -e "$V6" 2>/dev/null | grep -iE "zfs|zpool|spl" | tail -8 || true
  step "готово" ;;
*) echo "PHASE: config|prepare|install|apply" >&2; exit 2 ;;
esac
