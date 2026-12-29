#!/bin/bash
# Plex на домашнем NAS (нода `nas`, role=home). Нужны: нода nas Ready с пулом tank в /var/mnt/tank (talos/worker/nas/).
#   PLEX_CLAIM (необязательно): kubectl -n plex create secret generic plex-claim --from-literal=PLEX_CLAIM=claim-xxxx  (токен живёт 4 минуты; перед первым стартом)
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "namespace plex"
ensure_ns plex pod-security.kubernetes.io/enforce=privileged     # hostPath, privileged (/dev/dri)
step "идентичность сервера (Secret plex-identity: тот же сервер в аккаунте после чистого редеплоя)"
# identity.yaml создаётся из identity.example.yaml или save-identity.sh (секрет, не публиковать)
[ -f "$HERE/identity.yaml" ] && kubectl apply "${KDRY[@]}" -f "$HERE/identity.yaml" 2>&1 | grep -v "would violate PodSecurity" || true
step "Plex $PLEX_VERSION (Deployment на ноде role=home)"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/plex.yaml.tmpl")" 2>&1 | grep -v "would violate PodSecurity" || true
[ "$DRY" = 1 ] || echo "первый старт: kubectl -n plex rollout status deploy/plex --timeout=600s ; веб: http://192.0.2.10:32400/web (из LAN)"
step "Plex снаружи через Gateway: Service + HTTPRoute (слушатель https-plex и сертификат plex.example.com — kube/gateway/gateway.yaml, применять раньше)"
kubectl apply "${KDRY[@]}" -f "$HERE/routes.yaml" 2>&1 | grep -v "would violate PodSecurity" || true
step "экспортёр метрик Plex (токен из plex-identity; нужны CRD из operators/prometheus-crds)"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/exporter.yaml.tmpl")" 2>&1 | grep -v "would violate PodSecurity" || true
