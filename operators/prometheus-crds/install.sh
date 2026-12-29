#!/bin/bash
# CRD prometheus-operator: схемы ServiceMonitor/PodMonitor/PrometheusRule. Ставятся ДО Cilium/Longhorn/cert-manager/CNPG (их чарты с serviceMonitor.enabled требуют CRD) и ДО victoria-metrics-operator (он следит за CRD только с момента старта).
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "CRD prometheus-operator $PROM_CRDS_VERSION"
helm_install prometheus-operator-crds prometheus-operator-crds monitoring https://prometheus-community.github.io/helm-charts "$PROM_CRDS_VERSION" "$HERE/values.yaml"
