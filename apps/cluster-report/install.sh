#!/bin/bash
# Недельный отчёт о кластере в Telegram: CronJob на ноде nas запускает Claude Code (Haiku, read-only) и шлёт сводку в группу alerts_group.
# Нужны: образ в реестре (apps/cluster-report/build.sh, PUSH=1), Secret registry-pull (токен read_registry) и claude-oauth (токен подписки) — оба создаются вручную, README, мониторинг (VictoriaMetrics), Secret monitoring/telegram-bot.
# Идемпотентно. Прод: LAB=0 ./apps/cluster-report/install.sh ; проверка: LAB=0 DRY=1 … (на первой установке namespace ещё нет — namespaced-объекты в DRY дадут NotFound, это нормально).
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "namespace cluster-report"
ensure_ns cluster-report
step "Secret telegram-bot: копия токена из monitoring (значение не печатается)"
kubectl -n monitoring get secret telegram-bot -o json \
  | jq '{apiVersion: "v1", kind: "Secret", metadata: {name: "telegram-bot", namespace: "cluster-report"}, type: "Opaque", data: {token: .data.token}}' \
  | kubectl apply "${KDRY[@]}" -f - >/dev/null || [ "$DRY" = 1 ]
step "скрипты, промпт и справка (ConfigMap cluster-report-scripts из apps/cluster-report/scripts/)"
kubectl -n cluster-report create configmap cluster-report-scripts --from-file="$HERE/scripts" --dry-run=client -o yaml | kubectl apply "${KDRY[@]}" -f - >/dev/null || [ "$DRY" = 1 ]
step "память отчёта (ConfigMap cluster-report-state; создаётся один раз, содержимое не перезаписывается)"
if [ "$DRY" != 1 ] && ! kubectl -n cluster-report get cm cluster-report-state >/dev/null 2>&1; then
  kubectl -n cluster-report create configmap cluster-report-state --from-literal=date=
fi
step "RBAC (только чтение), сетевая политика, CronJob (${CLUSTER_REPORT_SCHEDULE}, UTC)"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/cluster-report.yaml.tmpl")"
if [ "$DRY" != 1 ] && ! kubectl -n cluster-report get secret registry-pull >/dev/null 2>&1; then
  echo "ВНИМАНИЕ: нет Secret registry-pull — образ с registry.example.com не скачается (проект приватный). Создание — README, шаг «Токен реестра»."
fi
if [ "$DRY" != 1 ] && ! kubectl -n cluster-report get secret claude-oauth >/dev/null 2>&1; then
  echo "ВНИМАНИЕ: нет Secret claude-oauth — без него запуск не стартует. Токен: на своей машине \`claude setup-token\`, затем"
  echo "  read -rs T; kubectl -n cluster-report create secret generic claude-oauth --from-literal=token=\"\$T\"; unset T"
fi
[ "$DRY" = 1 ] || echo "пробный запуск: kubectl -n cluster-report create job report-test --from=cronjob/cluster-report && kubectl -n cluster-report logs -f job/report-test ; убрать: kubectl -n cluster-report delete job report-test"
