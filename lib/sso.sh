#!/bin/bash
# Общие шаги для веб-панелей за oauth2-proxy с входом через GitLab. Подключать ПОСЛЕ lib/common.sh:   . "$HERE/../../lib/common.sh"; . "$ROOT/lib/sso.sh"
# Пример (apps/home/install.sh): sso_require_group; sso_secret home; sso_publish home-example-com; sso_proxy oauth2-proxy home "$HOME_FQDN" http://home-page:8080 home
# Новая панель = CNAME + строка в таблице apps/home/index.html + redirect URI в OAuth-приложении GitLab + листенер и Certificate в kube/gateway/gateway.yaml + свой routes (HTTPRoute) у приложения.

# без группы пустил бы любой аккаунт GitLab
sso_require_group() { [ -n "${SSO_GITLAB_GROUP:-}" ] || { echo "SSO_GITLAB_GROUP пуст в cluster.env — без группы пустил бы любой аккаунт GitLab"; exit 1; }; }

# sso_secret <ns>: копия Secret oauth2-proxy из kubevirt-manager (там он создаётся вручную) в указанный namespace; значения не печатаются
sso_secret() {
  local ns=$1; [ "$DRY" = 1 ] && return 0
  kubectl -n "$ns" get secret oauth2-proxy >/dev/null 2>&1 && return 0
  step "секрет oauth2-proxy: копия из kubevirt-manager в $ns (то же OAuth-приложение GitLab)"
  kubectl -n kubevirt-manager get secret oauth2-proxy -o json \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); m=d["metadata"]; [m.pop(k,None) for k in ("namespace","uid","resourceVersion","creationTimestamp","managedFields","ownerReferences","annotations")]; print(json.dumps(d))' \
    | kubectl -n "$ns" apply -f - >/dev/null
}

# sso_cert <имя Certificate из kube/gateway/gateway.yaml>: выпустить сертификат ДО листенера и дождаться Ready (нужен DNS имени)
sso_cert() {
  local cert=$1; [ "$DRY" = 1 ] && return 0
  if ! kubectl -n gateway get certificate "$cert" >/dev/null 2>&1; then
    step "сертификат $cert (Let's Encrypt, до листенера; нужен DNS имени)"
    python3 - "$ROOT/kube/gateway/gateway.yaml" "$cert" <<'PY' | kubectl apply -f - >/dev/null
import sys, yaml
for d in yaml.safe_load_all(open(sys.argv[1])):
    if d and d.get("kind") == "Certificate" and d["metadata"]["name"] == sys.argv[2]:
        print("---"); print(yaml.safe_dump(d))
PY
  fi
  kubectl -n gateway wait "certificate/$cert" --for=condition=Ready --timeout=300s
}

# sso_gateway: применить Gateway (листенеры; сертификаты уже должны быть Ready)
sso_gateway() { [ "$DRY" = 1 ] && return 0; step "Gateway: листенеры"; bash "$ROOT/kube/gateway/install.sh" 2>&1 | grep -v -i "would violate" | tail -3; }

# sso_publish <Certificate>: сертификат, затем листенеры (для одной панели)
sso_publish() { sso_cert "$1"; sso_gateway; }

# sso_proxy <имя Deployment/Service> <namespace> <fqdn> <upstream-url> <роль ноды: home|mail|any>
#   home — nas (toleration home); mail — нода m (toleration role=mail); any — любая нода (toleration role Exists: инфраструктурные панели)
sso_proxy() {
  export SSO_NAME=$1 SSO_NS=$2 SSO_FQDN=$3 SSO_UPSTREAM=$4
  case "$5" in
    home) SSO_NODE_SELECTOR='{role: home}'; SSO_TOLERATIONS='[{key: home, operator: Exists}]' ;;
    mail) SSO_NODE_SELECTOR='{role: mail}'; SSO_TOLERATIONS='[{key: role, operator: Equal, value: mail, effect: NoSchedule}]' ;;
    any)  SSO_NODE_SELECTOR='{}';           SSO_TOLERATIONS='[{key: role, operator: Exists}]' ;;
    *) echo "sso_proxy: роль ноды home|mail|any, получено '$5'"; return 2 ;;
  esac
  export SSO_NODE_SELECTOR SSO_TOLERATIONS
  local out="$OUTDIR/rendered/${SSO_NS}-${SSO_NAME}.yaml"; mkdir -p "$OUTDIR/rendered"
  envsubst "$ENV_VARS "'$SSO_NAME $SSO_NS $SSO_FQDN $SSO_UPSTREAM $SSO_NODE_SELECTOR $SSO_TOLERATIONS' < "$ROOT/lib/oauth2-proxy.yaml.tmpl" > "$out"
  if grep -n '\${' "$out" >&2; then echo "нерасшифрованные переменные в $out" >&2; return 1; fi
  kubectl apply "${KDRY[@]}" -f "$out" >/dev/null
  [ "$DRY" = 1 ] || kubectl -n "$SSO_NS" rollout status "deploy/$SSO_NAME" --timeout=120s
}
