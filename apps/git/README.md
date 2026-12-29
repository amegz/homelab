# GitLab

**Компоненты:** GitLab EE (Omnibus, один контейнер, встроенный Redis и реестр образов), PostgreSQL 18 `gitlab-db` (CNPG).

**Устройство**
- Нода `n3` (`role=git`), namespace `gitlab` (pod-security `privileged`).
- TLS терминирует Gateway: `git.example.com` (веб) и `registry.example.com` (реестр); внутри HTTP.
- SSH git на порту 22 — `LoadBalancer` на адресах из пула `git`.
- Тома Longhorn: данные, `/etc/gitlab`, логи; база — отдельный кластер CNPG.

**Особенности**
- Режим малой памяти: один воркер Puma (single mode не используется), 5 потоков Sidekiq, без KAS и встроенного Prometheus.
- `postStart` подменяет клиентов PostgreSQL на версию 18 (нужно для `gitlab-backup`).
- Метрики: лёгкие экспортёры и `podmonitor.yaml`; Puma и Sidekiq слушают только IPv4, поэтому для них отдельный IPv4-Service.
- `certificate-git.yaml` применяется вручную, когда DNS `git.example.com` указывает на ноду.
