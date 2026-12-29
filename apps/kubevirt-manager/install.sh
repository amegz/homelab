#!/bin/bash
# Веб-интерфейс ВМок (KubeVirt Manager) за oauth2-proxy с входом через GitLab. Нужны: apps/kubevirt (KubeVirt, CDI, ns vms), Longhorn не нужен.
# Часть 1 (всегда): приложение внутри кластера, ClusterIP. Часть 2 (когда готовы данные): oauth2-proxy + маршрут + сертификат/листенер на Gateway.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "namespace, CRD каталога образов, PriorityClass'ы, урезанный RBAC (запись только в vms)"
kubectl apply "${KDRY[@]}" -f "$HERE/ns.yaml" >/dev/null
kubectl apply "${KDRY[@]}" -f "$HERE/crd.yaml" -f "$HERE/pc.yaml" >/dev/null
kubectl apply "${KDRY[@]}" -f "$HERE/rbac.yaml" >/dev/null     # нужен namespace vms (apps/kubevirt/ns-vms.yaml)
step "KubeVirt Manager $KUBEVIRT_MANAGER_VERSION (ClusterIP, доступ только от oauth2-proxy)"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/kubevirt-manager.yaml.tmpl")" >/dev/null
[ "$DRY" = 1 ] || kubectl -n kubevirt-manager rollout status deploy/kubevirt-manager --timeout=180s
. "$ROOT/lib/sso.sh"
step "oauth2-proxy (вход через GitLab, общий шаблон lib/oauth2-proxy.yaml.tmpl)"
sso_require_group
if [ "$DRY" != 1 ] && ! kubectl -n kubevirt-manager get secret oauth2-proxy >/dev/null 2>&1; then
  cat <<MSG
   пропуск: нет Secret oauth2-proxy. В GitLab (Admin -> Applications) создать приложение: redirect URI https://$VMS_FQDN/oauth2/callback, scopes openid, profile, email, Confidential. Затем:
     kubectl -n kubevirt-manager create secret generic oauth2-proxy --from-literal=client-id=<Application ID> --from-literal=client-secret=<Secret> --from-literal=cookie-secret="\$(openssl rand -hex 16)"
   Перед маршрутом: DNS $VMS_FQDN, Certificate vms-example-com и листенер https-vms в kube/gateway/gateway.yaml (сначала только Certificate).
MSG
  exit 0; fi
sso_proxy oauth2-proxy kubevirt-manager "$VMS_FQDN" http://kubevirt-manager:8080 home
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/routes.yaml.tmpl")" >/dev/null
step "готово: https://$VMS_FQDN (вход через GitLab, группа $SSO_GITLAB_GROUP)"
