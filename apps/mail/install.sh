#!/bin/bash
# Почта: PostgreSQL (CNPG) -> Stalwart -> порты наружу -> Bulwark и маршруты -> начальная настройка через API. Нужны: longhorn, cnpg, cert-manager, gateway.
#   CONFIGURE=0  не запускать stalwart-configure.py;   DRY=1  только проверка манифестов.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"

step "PostgreSQL stalwart-db (CNPG)"
kubectl apply "${KDRY[@]}" -f "$HERE/postgres.yaml"
kwait cluster.postgresql.cnpg.io/stalwart-db mail Ready 600s

if [ "$DRY" != 1 ] && ! kubectl -n mail get secret stalwart-admin >/dev/null 2>&1; then
  step "секрет stalwart-admin (случайный пароль; прочитать: kubectl -n mail get secret stalwart-admin -o jsonpath='{.data.recovery-admin}' | base64 -d)"
  kubectl -n mail create secret generic stalwart-admin --from-literal=recovery-admin="admin:$(openssl rand -base64 24 | tr -d '/+=' | cut -c1-24)" >/dev/null
fi

step "Stalwart $STALWART_VERSION"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/stalwart.yaml.tmpl")" 2>&1 | grep -v "would violate PodSecurity" || true
kwait certificate/stalwart-tls mail Ready 300s
step "почтовые порты наружу (LoadBalancer 25/465/587/993/143)"
kubectl apply "${KDRY[@]}" -f "$HERE/stalwart-lb.yaml"
[ "$DRY" = 1 ] || kubectl -n mail rollout status deploy/stalwart --timeout=300s

step "Bulwark Webmail $BULWARK_VERSION (m.example.com) и маршруты Gateway (m.example.com -> Bulwark, mail.example.com -> Stalwart)"
if [ "$DRY" != 1 ] && ! kubectl -n mail get secret bulwark-session >/dev/null 2>&1; then
  kubectl -n mail create secret generic bulwark-session --from-literal=session-secret="$(openssl rand -base64 48 | tr -d '/+=\n' | cut -c1-48)" >/dev/null
fi
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/bulwark.yaml.tmpl")"
kwait certificate/mail-example-com gateway Ready 300s
[ "$DRY" = 1 ] || kubectl -n mail rollout status deploy/bulwark --timeout=300s
kubectl apply "${KDRY[@]}" -f "$HERE/web-routes.yaml"

if [ "$DRY" != 1 ] && [ "${CONFIGURE:-1}" = 1 ]; then
  step "начальная настройка Stalwart через API (stalwart-configure.py, идемпотентно)"
  kubectl -n mail port-forward svc/stalwart 18080:8080 >/dev/null 2>&1 & PF=$!
  trap 'kill $PF 2>/dev/null || true' EXIT
  for i in $(seq 1 30); do curl -s -o /dev/null -m 2 http://127.0.0.1:18080/ && break; sleep 1; done
  STALWART_CRED="$(kubectl -n mail get secret stalwart-admin -o jsonpath='{.data.recovery-admin}' | base64 -d)" python3 -I "$HERE/stalwart-configure.py"
fi
