#!/bin/bash
# Утилиты ZFS для tank на домашнем NAS (нода `nas`, role=home): toolbox, еженедельные снимки, плановый scrub. Нужны: нода nas Ready с расширением siderolabs/zfs (версия = ZFS_EXT_VERSION).
# Нужны CRD ServiceMonitor (operators/prometheus-crds) для экспортёра метрик. Идемпотентно. Прод: LAB=0 ./apps/zfs-tools/install.sh ; проверка: LAB=0 DRY=1 … (на первой установке namespace ещё нет — namespaced-объекты в DRY дадут NotFound, это нормально).
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "namespace zfs-tools"
ensure_ns zfs-tools pod-security.kubernetes.io/enforce=privileged     # privileged-поды (/dev/zfs, SMART)
step "скрипты и предохранители (ConfigMap zfs-scripts из apps/zfs-tools/scripts/)"
kubectl -n zfs-tools create configmap zfs-scripts --from-file="$HERE/scripts" --dry-run=client -o yaml | kubectl apply "${KDRY[@]}" -f - 2>&1 | grep -v "would violate PodSecurity" || true
step "toolbox (всегда запущен), экспортёр метрик, CronJob zfs-snapshot (вс 03:00), CronJob zfs-scrub (приостановлен)"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/zfs-tools.yaml.tmpl")" 2>&1 | grep -v "would violate PodSecurity" || true
[ "$DRY" = 1 ] || echo "дальше: apps/zfs-tools/zt.sh zpool status ; первый снимок: kubectl -n zfs-tools create job zfs-snapshot-first --from=cronjob/zfs-snapshot"
