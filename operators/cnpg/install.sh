#!/bin/bash
# CloudNativePG: только оператор. Кластеры PostgreSQL — в приложениях (apps/*).
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "CloudNativePG $CNPG_VERSION"
helm_install cnpg cloudnative-pg cnpg-system https://cloudnative-pg.github.io/charts "$CNPG_VERSION" "$HERE/values.yaml"
step "PodMonitor метрик кластеров PostgreSQL (нужны CRD из operators/prometheus-crds)"
kubectl apply "${KDRY[@]}" -f "$HERE/podmonitor.yaml" >/dev/null
