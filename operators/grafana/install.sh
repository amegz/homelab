#!/bin/bash
# grafana-operator (нода nas). Чарт публикуется в OCI-реестре Grafana. Саму Grafana (CR) ставит apps/monitoring.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "grafana-operator $GRAFANA_OPERATOR_VERSION"
ensure_ns monitoring
mode=(--wait --timeout 10m); [ "$DRY" = 1 ] && mode=(--dry-run=server)
# Helm не обновляет CRD из crds/ чарта, а новые версии добавляют CRD (5.26 — grafanasilences; без него контроллер оператора падает при старте): применяем сами, до оператора
helm show crds oci://ghcr.io/grafana/helm-charts/grafana-operator --version "$GRAFANA_OPERATOR_VERSION" | kubectl apply "${KDRY[@]}" --server-side --force-conflicts -f - >/dev/null
helm upgrade --install grafana-operator oci://ghcr.io/grafana/helm-charts/grafana-operator --namespace monitoring --version "$GRAFANA_OPERATOR_VERSION" -f "$HERE/values.yaml" "${mode[@]}" >/dev/null
