#!/bin/bash
# Longhorn: основной класс (1 реплика, strict-local) + longhorn-replicated.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "Longhorn $LONGHORN_VERSION"
ensure_ns longhorn-system pod-security.kubernetes.io/enforce=privileged
helm_install longhorn longhorn longhorn-system https://charts.longhorn.io "$LONGHORN_VERSION" "$HERE/values.yaml"
kubectl apply "${KDRY[@]}" -f "$HERE/storageclass-replicated.yaml"
kubectl apply "${KDRY[@]}" -f "$HERE/networkpolicy-metrics.yaml"   # сборщику метрик (vmagent) нужен доступ к manager:9500
