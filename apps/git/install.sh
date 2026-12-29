#!/bin/bash
# GitLab на ноде role=git. Нужны: longhorn, gateway (слушатели https-git/https-registry), cilium (пул git), нода n2 с меткой/taint role=git.
#   RESTORE и перенос данных — отдельно, вручную: вручную.   Сертификат git.example.com: certificate-git.yaml (после переключения DNS).
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "namespace gitlab"
ensure_ns gitlab pod-security.kubernetes.io/enforce=privileged     # Omnibus запускается от root, нужен sshd/chown
step "PostgreSQL gitlab-db (CNPG, PG 18)"
kubectl apply "${KDRY[@]}" -f "$HERE/postgres.yaml"
kwait cluster.postgresql.cnpg.io/gitlab-db gitlab Ready 600s
step "GitLab $GITLAB_VERSION (Deployment, тома, сервисы)"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/gitlab.yaml.tmpl")" 2>&1 | grep -v "would violate PodSecurity" || true
step "метрики GitLab (PodMonitor; экспортёры включены в GITLAB_OMNIBUS_CONFIG)"
kubectl apply "${KDRY[@]}" -f "$HERE/podmonitor.yaml"
step "маршруты git.example.com, registry.example.com"
kubectl apply "${KDRY[@]}" -f "$HERE/routes.yaml"
[ "$DRY" = 1 ] || echo "первый старт = reconfigure на пустых томах (~5-10 мин): kubectl -n gitlab rollout status deploy/gitlab --timeout=1200s; логи: kubectl -n gitlab logs -f deploy/gitlab"
