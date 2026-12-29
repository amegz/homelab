#!/bin/bash
# Применить папки, дашборды и правила алертов Grafana из всего репозитория (сначала папки, потом всё остальное).
# Источники: apps/monitoring/folders.yaml и все */dashboards.yaml, */alerts.yaml (генерируются <компонент>/dashboards.py, см. apps/monitoring/dashgen/README.md).
# Нужны: Grafana из install.sh, GrafanaContactPoint/политика (alerting.yaml). Запуск: LAB=0 ./apps/monitoring/dashboards.sh   (DRY=1 — проверка на сервере)
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "папки Grafana"
kubectl apply "${KDRY[@]}" -f "$HERE/folders.yaml" >/dev/null
step "дашборды и правила алертов (пачками по компонентам: оператор Grafana не любит залп)"
while IFS= read -r f; do
  echo "  $f"
  kubectl apply "${KDRY[@]}" -f "$f" >/dev/null
  [ "$DRY" = 1 ] || sleep 5
done < <(find "$ROOT" -path "$ROOT/.git" -prune -o \( -name dashboards.yaml -o -name alerts.yaml \) -print | sort)
echo "готово; статусы: kubectl get grafanadashboard,grafanaalertrulegroup -A"
