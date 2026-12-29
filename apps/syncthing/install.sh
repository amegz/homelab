#!/bin/bash
# Syncthing на домашнем NAS (нода nas): синхронизация папок tank с телефонами/ноутбуками; GUI за oauth2-proxy (GitLab).
# Нужны: нода nas Ready с tank; apps/kubevirt-manager (OAuth-секрет GitLab). Порядок: ns -> секрет OIDC -> идентичность (Secret из identity.yaml) -> ConfigMap config.xml -> Syncthing -> [DNS есть?] сертификат + листенер + oauth2-proxy + маршрут.
# Перед веб-частью владелец делает: DNS $SYNCTHING_FQDN (CNAME на home.example.com) и в OAuth-приложении GitLab redirect URI https://$SYNCTHING_FQDN/oauth2/callback.
# Без DNS ставится всё, кроме GUI-маршрута: синхронизация (hostPort 22000) уже работает; повторный запуск добавит остальное. На роутере нужен проброс 22000 tcp+udp (IPv4) / разрешение IPv6 на nas.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"; . "$ROOT/lib/sso.sh"
sso_require_group
step "namespace syncthing (privileged: hostPath tank на запись, hostPort 22000)"
ensure_ns syncthing pod-security.kubernetes.io/enforce=privileged
sso_secret syncthing
if [ -f "$HERE/identity.yaml" ]; then
  step "идентичность устройства (Secret syncthing-identity из identity.yaml)"
  kubectl apply "${KDRY[@]}" -f "$HERE/identity.yaml" >/dev/null
else
  echo "нет apps/syncthing/identity.yaml: Syncthing создаст НОВУЮ идентичность (другой ID устройства — партнёры должны подтвердить NAS заново)."
fi
step "config.xml (ConfigMap syncthing-config: затравка, берётся только на пустом состоянии)"
kubectl -n syncthing create configmap syncthing-config --from-file=config.xml="$HERE/config.xml" --dry-run=client -o yaml | kubectl apply "${KDRY[@]}" -f - >/dev/null
step "Syncthing $SYNCTHING_VERSION (nas)"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/syncthing.yaml.tmpl")" 2>&1 | grep -v "would violate PodSecurity" || true
[ "$DRY" = 1 ] || kubectl -n syncthing rollout status deploy/syncthing --timeout=300s
if [ -z "$(dig +short @1.1.1.1 "$SYNCTHING_FQDN" 2>/dev/null)" ]; then
  echo "DNS $SYNCTHING_FQDN не резолвится (нужен CNAME на home.example.com): сертификат, листенер, oauth2-proxy и GUI-маршрут пропущены. Повторить после DNS."
  exit 0
fi
sso_publish syncthing-example-com
sso_proxy oauth2-proxy syncthing "$SYNCTHING_FQDN" http://syncthing:8384 home
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/routes.yaml.tmpl")" >/dev/null
step "готово: https://$SYNCTHING_FQDN (вход через GitLab, группа $SSO_GITLAB_GROUP); синхронизация: hostPort 22000 tcp+udp"
