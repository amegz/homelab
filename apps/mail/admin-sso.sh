#!/bin/bash
# Админка почты за oauth2-proxy (вход через GitLab): https://$MAILADMIN_FQDN. Нужны: ns mail со Stalwart, apps/kubevirt-manager (OAuth-секрет), cert-manager, Gateway.
# Порядок: секрет oauth2-proxy -> сертификат -> листенер Gateway -> oauth2-proxy-admin (общий шаблон lib/, нода m) + маршрут.
# Перед запуском: DNS $MAILADMIN_FQDN (CNAME на m.example.com); в OAuth-приложении GitLab redirect URI https://$MAILADMIN_FQDN/oauth2/callback.
# Редирект /admin на mail.example.com — в apps/mail/web-routes.yaml (применяется отдельно).
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"; . "$ROOT/lib/sso.sh"
sso_require_group
sso_secret mail
sso_publish mailadmin-example-com
step "oauth2-proxy-admin и маршрут"
sso_proxy oauth2-proxy-admin mail "$MAILADMIN_FQDN" http://stalwart:8080 mail
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/admin-routes.yaml.tmpl")" >/dev/null
step "готово: https://$MAILADMIN_FQDN (вход GitLab, группа $SSO_GITLAB_GROUP, затем вход админа Stalwart)"
