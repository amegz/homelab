#!/bin/bash
# Недельная проверка версий ПО кластера: CronJob на ноде nas находит новые major/minor релизы, Claude Code (Haiku, без инструментов) разбирает changelog, итог — в Telegram.
# Нужны: образ cluster-report с python3 (apps/cluster-report/build.sh, тег в CLUSTER_REPORT_IMAGE), установленный apps/cluster-report (из его namespace копируются Secret claude-oauth и registry-pull),
# Secret monitoring/telegram-bot. Идемпотентно. Прод: LAB=0 ./apps/version-watch/install.sh ; проверка: LAB=0 DRY=1 … (на первой установке namespace ещё нет — namespaced-объекты в DRY дадут NotFound, это нормально).
# ВАЖНО: текущие версии берутся из КОПИИ cluster.env (ConfigMap version-watch-config), поэтому после любого изменения версии в cluster.env запускайте этот установщик заново, иначе отчёт будет сравнивать со старыми версиями.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"

# copy_secret <namespace-источник> <имя> — копия Secret в version-watch (значения не печатаются)
copy_secret() {
  kubectl -n "$1" get secret "$2" -o json \
    | jq '{apiVersion: "v1", kind: "Secret", metadata: {name: .metadata.name, namespace: "version-watch"}, type: .type, data: .data}' \
    | kubectl apply "${KDRY[@]}" -f - >/dev/null || [ "$DRY" = 1 ]
}

step "namespace version-watch"
ensure_ns version-watch
step "Secret telegram-bot (из monitoring), claude-oauth и registry-pull (из cluster-report): копии, значения не печатаются"
copy_secret monitoring telegram-bot
copy_secret cluster-report claude-oauth
copy_secret cluster-report registry-pull
step "скрипты, watchlist и промпты (ConfigMap version-watch-scripts), копия cluster.env (ConfigMap version-watch-config)"
kubectl -n version-watch create configmap version-watch-scripts --from-file="$HERE/scripts" --from-file=watchlist.json="$HERE/watchlist.json" --dry-run=client -o yaml | kubectl apply "${KDRY[@]}" -f - >/dev/null || [ "$DRY" = 1 ]
kubectl -n version-watch create configmap version-watch-config --from-file=cluster.env="$ROOT/cluster.env" --dry-run=client -o yaml | kubectl apply "${KDRY[@]}" -f - >/dev/null || [ "$DRY" = 1 ]
step "состояние (ConfigMap version-watch-state; создаётся один раз, содержимое не перезаписывается)"
if [ "$DRY" != 1 ] && ! kubectl -n version-watch get cm version-watch-state >/dev/null 2>&1; then
  kubectl -n version-watch create configmap version-watch-state --from-literal=state='{"reported":{}}'
fi
step "RBAC (только свой ConfigMap), сетевая политика, CronJob (${VERSION_WATCH_SCHEDULE}, UTC)"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/version-watch.yaml.tmpl")"
[ "$DRY" = 1 ] || echo "пробный запуск: kubectl -n version-watch create job watch-test --from=cronjob/version-watch && kubectl -n version-watch logs -f job/watch-test ; убрать: kubectl -n version-watch delete job watch-test (пробный запуск запоминает сообщённые версии: чтобы они прозвучали снова на плановом запуске, очистить состояние — README)"
