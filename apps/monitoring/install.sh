#!/bin/bash
# Мониторинг на ноде nas: VictoriaMetrics (метрики, 12 мес.) + Grafana (дашборды и алерты, БД — отдельный CNPG-кластер).
# Нужны: operators/prometheus-crds, victoria-metrics, grafana, cnpg; нода nas с nas-local; OAuth-секрет GitLab (apps/kubevirt-manager); apps/zfs-tools и smartctl — метрики ZFS/SMART.
# Порядок: ns -> экспортёры (kube-state-metrics, node-exporter, smartctl) -> Postgres Grafana -> VMSingle/VMAgent + цели -> Grafana -> [DNS есть?] сертификат + листенер + маршрут.
# Перед веб-частью владелец делает: DNS $GRAFANA_FQDN (CNAME на home.example.com) и в OAuth-приложении GitLab redirect URI https://$GRAFANA_FQDN/login/gitlab.
# Без DNS ставится всё, кроме внешнего маршрута; повторный запуск добавит остальное.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"; . "$ROOT/lib/sso.sh"
sso_require_group
step "namespace monitoring (хранилище, Grafana) и monitoring-agents (privileged: hostNetwork/hostPath/диски)"
ensure_ns monitoring
ensure_ns monitoring-agents pod-security.kubernetes.io/enforce=privileged
PC=https://prometheus-community.github.io/helm-charts
step "kube-state-metrics $KSM_CHART_VERSION"
helm_install kube-state-metrics kube-state-metrics monitoring "$PC" "$KSM_CHART_VERSION" "$HERE/ksm-values.yaml"
step "node-exporter $NODE_EXPORTER_CHART_VERSION (все ноды, за kube-rbac-proxy)"
helm_install node-exporter prometheus-node-exporter monitoring-agents "$PC" "$NODE_EXPORTER_CHART_VERSION" "$HERE/node-exporter-values.yaml"
step "право vmagent читать node-exporter (kube-rbac-proxy)"
kubectl apply "${KDRY[@]}" -f "$HERE/rbac.yaml" >/dev/null
step "smartctl-exporter $SMARTCTL_EXPORTER_CHART_VERSION (nas)"
helm_install smartctl-exporter prometheus-smartctl-exporter monitoring-agents "$PC" "$SMARTCTL_EXPORTER_CHART_VERSION" "$HERE/smartctl-values.yaml"
step "blackbox-exporter $BLACKBOX_CHART_VERSION (n3): проверки доступности и сертификатов"
helm_install blackbox prometheus-blackbox-exporter monitoring "$PC" "$BLACKBOX_CHART_VERSION" "$HERE/blackbox-values.yaml"
step "PostgreSQL для Grafana (CNPG grafana-db, nas-local)"
kubectl apply "${KDRY[@]}" -f "$HERE/postgres.yaml" >/dev/null
[ "$DRY" = 1 ] || { kubectl -n monitoring wait cluster/grafana-db --for=condition=Ready --timeout=300s; }
step "VictoriaMetrics $VM_VERSION: VMSingle (хранение $VM_RETENTION_MONTHS мес., $VM_STORAGE_SIZE) и сборщики VMAgent"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/vm.yaml.tmpl")" >/dev/null
step "цели сбора: kubelet/cAdvisor, control plane (etcd, scheduler, controller-manager, apiserver)"
kubectl apply "${KDRY[@]}" -f "$HERE/scrape.yaml" -f "$HERE/control-plane.yaml" >/dev/null
kubectl apply "${KDRY[@]}" -f "$HERE/probes.yaml" >/dev/null     # проверки доступности (blackbox)
[ "$DRY" = 1 ] || { kubectl -n monitoring wait vmsingle/vm --for=jsonpath='{.status.updateStatus}'=operational --timeout=300s; kubectl -n monitoring wait vmagent/agent --for=jsonpath='{.status.updateStatus}'=operational --timeout=300s; }   # оператор создаёт Deployment/DaemonSet асинхронно: ждём статус CR, а не сами объекты
sso_secret monitoring
# создайте telegram-bot.yaml из telegram-bot.example.yaml
[ -f "$HERE/telegram-bot.yaml" ] && kubectl apply "${KDRY[@]}" -f "$HERE/telegram-bot.yaml" >/dev/null     # токен бота для алертов (секрет в git осознанно)
step "Grafana $GRAFANA_VERSION (grafana-operator): CR Grafana, источник данных VictoriaMetrics"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/grafana.yaml.tmpl")" >/dev/null
[ "$DRY" = 1 ] || kubectl -n monitoring wait grafana/grafana --for=jsonpath='{.status.stage}'=complete --timeout=300s
step "алерты в Telegram: contact point и корневая политика (правил пока нет)"
kubectl apply "${KDRY[@]}" -f "$HERE/alerting.yaml" >/dev/null
if [ -z "$(dig +short @1.1.1.1 "$GRAFANA_FQDN" 2>/dev/null)" ]; then
  echo "DNS $GRAFANA_FQDN не резолвится (нужен CNAME на home.example.com): сертификат, листенер и маршрут пропущены. Повторить после DNS."
  exit 0
fi
sso_publish grafana-example-com
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/routes.yaml.tmpl")" >/dev/null
step "готово: https://$GRAFANA_FQDN (вход через GitLab, группа $SSO_GITLAB_GROUP, роль Admin)"
