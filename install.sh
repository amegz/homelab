#!/bin/bash
# Установка компонентов кластера. Каждый компонент — свой install.sh в своей папке (запускается и отдельно).
#   ./install.sh --list                     список компонентов и порядок
#   ./install.sh                            все компоненты по порядку
#   ./install.sh cert-manager cnpg          только перечисленные
#   ./install.sh --dry-run [...]            проверка на сервере без изменений (кластер уже должен стоять)
#   ./install.sh talos                      установка Talos (PHASE=prepare|install, см. talos/install.sh); в общий порядок не входит
# Адреса, версии, e-mail — cluster.env.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
declare -A DIR=(
  [talos]=talos
  [gateway-api]=kube/gateway-api [prometheus-crds]=operators/prometheus-crds [cilium]=kube/cilium [longhorn]=kube/longhorn [metrics-server]=kube/metrics-server
  [cert-manager]=operators/cert-manager [cnpg]=operators/cnpg [vm-operator]=operators/victoria-metrics [grafana-operator]=operators/grafana
  [gateway]=kube/gateway [mail]=apps/mail [git]=apps/git [monitoring]=apps/monitoring )
ORDER=(gateway-api prometheus-crds cilium longhorn metrics-server cert-manager cnpg vm-operator grafana-operator gateway mail git monitoring)

want=(); export DRY="${DRY:-0}"
for a in "$@"; do
  case "$a" in
    --list) for c in "${ORDER[@]}"; do printf '%-15s %s\n' "$c" "${DIR[$c]}"; done; printf '%-15s %s  (отдельно)\n' talos talos; exit 0 ;;
    --dry-run) export DRY=1 ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    *) [ -n "${DIR[$a]:-}" ] || { echo "неизвестный компонент: $a (см. --list)" >&2; exit 2; }; want+=("$a") ;;
  esac
done
[ ${#want[@]} -gt 0 ] || want=("${ORDER[@]}")
echo "$([ "$DRY" = 1 ] && echo 'режим проверки (dry-run), ')компоненты: ${want[*]}"
for c in "${want[@]}"; do
  echo "=== $c"; bash "$ROOT/${DIR[$c]}/install.sh"
done
echo "=== готово"
