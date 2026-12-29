#!/bin/bash
# Immich (фото и видео) на домашнем NAS (нода nas): сервер, ML (CPU), Valkey, PostgreSQL с VectorChord (CNPG).
# Нужны: нода nas Ready; operators/cnpg; на tank каталоги immich/storage и immich/import (создаёт владелец один раз, см. README).
# Порядок: ns -> проверка каталогов tank -> PostgreSQL -> Immich -> [DNS есть?] сертификат + листенер Gateway + маршрут.
# Перед веб-частью владелец делает: DNS $IMMICH_FQDN (CNAME на home.example.com). Вход через GitLab настраивается ПОТОМ в веб-интерфейсе Immich (README), поэтому секретов OIDC установщик не трогает.
# Без DNS ставится всё, кроме внешнего маршрута; повторный запуск добавит остальное.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"; . "$ROOT/lib/sso.sh"
step "namespace immich (privileged: hostPath tank на запись и /var/lib/immich)"
ensure_ns immich pod-security.kubernetes.io/enforce=privileged
step "PostgreSQL Immich (CNPG immich-db, VectorChord, nas-local)"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/postgres.yaml.tmpl")" >/dev/null
[ "$DRY" = 1 ] || kubectl -n immich wait cluster/immich-db --for=condition=Ready --timeout=600s
step "Immich $IMMICH_VERSION: сервер, ML, Valkey (nas)"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/immich.yaml.tmpl")" 2>&1 | grep -v "would violate PodSecurity" || true
if [ "$DRY" != 1 ]; then
  kubectl -n immich rollout status deploy/valkey --timeout=180s
  kubectl -n immich rollout status deploy/immich-ml --timeout=600s
  kubectl -n immich rollout status deploy/immich-server --timeout=900s || { echo "сервер не поднялся: частая причина — нет каталогов на tank (kubectl -n immich describe pod -l app=immich-server), см. README"; exit 1; }
fi
if [ "$DRY" != 1 ] && ! kubectl -n immich get secret immich-api-key >/dev/null 2>&1; then
  echo "нет Secret immich-api-key: «входящие» (CronJob immich-inbox) не ставятся. Создать ключ в Immich (Аккаунт -> Ключи API) и: kubectl -n immich create secret generic immich-api-key --from-literal=key=…, затем повторить установщик"
else
  step "«входящие»: CronJob immich-inbox (каждые 10 мин: import -> Immich, затем удаление из import)"
  kubectl apply "${KDRY[@]}" -f "$(render "$HERE/inbox.yaml.tmpl")" >/dev/null
fi
if [ -z "$(dig +short @1.1.1.1 "$IMMICH_FQDN" 2>/dev/null)" ]; then
  echo "DNS $IMMICH_FQDN не резолвится (нужен CNAME на home.example.com): сертификат, листенер и маршрут пропущены. Повторить после DNS."
  exit 0
fi
sso_publish photo-example-com
step "маршрут https://$IMMICH_FQDN"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/routes.yaml.tmpl")" >/dev/null
step "готово: https://$IMMICH_FQDN — первый вход создаёт администратора; затем OIDC GitLab"
