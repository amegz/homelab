# Мониторинг

**Компоненты:** VictoriaMetrics (VMSingle), VMAgent, Grafana (grafana-operator) с PostgreSQL, kube-state-metrics, node-exporter, smartctl-exporter, blackbox-exporter.

**Устройство**
- Namespace `monitoring` и `monitoring-agents` (privileged: hostNetwork, доступ к дискам).
- Хранилище и Grafana — на `nas` (`nas-local`). Основной VMAgent на `nas` собирает kubelet/cAdvisor и ServiceMonitor/PodMonitor.
- Отдельный VMAgent на `m` с hostNetwork собирает etcd, scheduler, controller-manager и apiserver с localhost.
- node-exporter на всех нодах слушает localhost и отдаётся через kube-rbac-proxy.
- blackbox работает на `n3` (проверки не из домашней сети), цели — `probes.yaml`.
- Grafana: `grafana.example.com`, вход OIDC GitLab (группа `SSO_GITLAB_GROUP`, роль Admin).
- Алерты — в Telegram (`alerting.yaml`, секрет по образцу `telegram-bot.example.yaml`).

**Установка**
- `install.sh` — стек; `dashboards.sh` — папки, дашборды и правила из всего репозитория.
- Метрики etcd требуют патча `talos/controlplane-etcd-metrics.yaml`.

**Особенности**
- VictoriaMetrics и VMAgent запускаются с `enableTCP6` (адреса подов и нод — IPv6).
- `labelmap` в `scrape.yaml` берёт только нужные метки нод: VictoriaMetrics отбрасывает серии с большим числом меток.
- Дашборды и правила генерируются: [dashgen](dashgen/README.md).
