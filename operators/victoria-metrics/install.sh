#!/bin/bash
# victoria-metrics-operator (нода nas). Сами VMSingle/VMAgent — в apps/monitoring. Нужны: operators/prometheus-crds.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "victoria-metrics-operator $VM_OPERATOR_VERSION"
ensure_ns monitoring
helm_install vm-operator victoria-metrics-operator monitoring https://victoriametrics.github.io/helm-charts/ "$VM_OPERATOR_VERSION" "$HERE/values.yaml"
