#!/bin/bash
# Longhorn UI и Hubble UI за oauth2-proxy с входом через GitLab (https://$LONGHORN_FQDN, https://$HUBBLE_FQDN). Нужны: Longhorn, Cilium Hubble, Gateway, apps/kubevirt-manager (OAuth-секрет).
# Порядок: ns panels -> секрет -> сертификаты (оба, до листенеров) -> Gateway -> политики «в UI только свой прокси» -> два oauth2-proxy (общий шаблон lib/) -> маршруты.
# Перед запуском: DNS обоих имён (CNAME на m.example.com); в OAuth-приложении GitLab redirect URI https://<имя>/oauth2/callback для каждого.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"; . "$ROOT/lib/sso.sh"
sso_require_group
step "namespace panels"
kubectl apply "${KDRY[@]}" -f "$HERE/ns.yaml" >/dev/null
sso_secret panels
sso_cert longhorn-example-com
sso_cert hubble-example-com
sso_gateway
step "политики: в Longhorn UI и Hubble UI пускаем только свой oauth2-proxy"
kubectl apply "${KDRY[@]}" -f "$HERE/policies.yaml" >/dev/null
step "oauth2-proxy для Longhorn UI и Hubble UI"
sso_proxy oauth2-proxy-longhorn panels "$LONGHORN_FQDN" http://longhorn-frontend.longhorn-system.svc:80 any
sso_proxy oauth2-proxy-hubble   panels "$HUBBLE_FQDN"   http://hubble-ui.kube-system.svc:80 any
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/routes.yaml.tmpl")" >/dev/null
step "готово: https://$LONGHORN_FQDN и https://$HUBBLE_FQDN (вход через GitLab, группа $SSO_GITLAB_GROUP)"
