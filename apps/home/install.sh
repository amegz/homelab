#!/bin/bash
# Страница-оглавление домашних сервисов (https://$HOME_FQDN) за oauth2-proxy с входом через GitLab. Нужны: apps/kubevirt-manager (OAuth-секрет).
# Порядок: ns -> секрет oauth2-proxy (копия из ns kubevirt-manager) -> сертификат -> листенер Gateway -> ConfigMap + страница + oauth2-proxy (общий шаблон lib/) + маршрут.
# Перед первым запуском: DNS $HOME_FQDN (A -> n3, AAAA -> nas), в OAuth-приложении GitLab redirect URI https://$HOME_FQDN/oauth2/callback. Повторный запуск после правки index.html только обновляет страницу.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"; . "$ROOT/lib/sso.sh"
sso_require_group
step "namespace home"
kubectl create ns home --dry-run=client -o yaml | kubectl apply "${KDRY[@]}" -f - >/dev/null
sso_secret home
sso_publish home-example-com
step "страница (ConfigMap из index.html), nginx, oauth2-proxy, маршрут"
kubectl -n home create configmap home-page --from-file=index.html="$HERE/index.html" --dry-run=client -o yaml | kubectl apply "${KDRY[@]}" -f - >/dev/null
kubectl -n home create configmap home-nginx --from-file=default.conf="$HERE/nginx.conf" --dry-run=client -o yaml | kubectl apply "${KDRY[@]}" -f - >/dev/null   # конфиг отдельно: html-каталог не должен отдавать default.conf
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/home.yaml.tmpl")" >/dev/null
[ "$DRY" = 1 ] || kubectl -n home rollout status deploy/home-page --timeout=120s
sso_proxy oauth2-proxy home "$HOME_FQDN" http://home-page:8080 home
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/routes.yaml.tmpl")" >/dev/null
step "готово: https://$HOME_FQDN (вход через GitLab, группа $SSO_GITLAB_GROUP)"
