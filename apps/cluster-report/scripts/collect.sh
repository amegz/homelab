#!/bin/bash
# Сводка фактов о кластере для недельного отчёта: компактный текст в stdout. Только чтение (kubectl get/top, запросы к VictoriaMetrics).
# Каждый раздел независим: сбой одного не мешает остальным. Агент получает эту сводку и дальше копает сам (kubectl, vmq).
# Локальная проверка: KUBECONFIG=… VM_URL=http://127.0.0.1:18428 PATH=$PWD/apps/cluster-report/scripts:$PATH apps/cluster-report/scripts/collect.sh
export VM_URL="${VM_URL:-http://vmsingle-vm.monitoring.svc:8429}"
VMQ="$(dirname "$0")/vmq"

sec() { printf '\n### %s\n' "$1"; shift; "$@" 2>&1 | head -n "${LIMIT:-40}"; }
q()   { "$VMQ" "$1"; }

echo "Сводка собрана: $(date '+%Y-%m-%d %H:%M %Z'); окно «за неделю» = 7 суток"

sec "Ноды" kubectl get nodes -o wide
sec "Нагрузка нод сейчас (kubectl top)" kubectl top nodes
sec "Средняя загрузка CPU нод за 7 суток (0..1)" q '1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[7d]))'
sec "Память: доступно, доля от всей (сейчас)" q 'max by (instance) (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)'
sec "Файловые системы нод: свободная доля < 25% (реальные ФС)" q 'max by (instance, mountpoint, device) (node_filesystem_avail_bytes{fstype!~"tmpfs|overlay|squashfs|devtmpfs|ramfs"} / node_filesystem_size_bytes{fstype!~"tmpfs|overlay|squashfs|devtmpfs|ramfs"}) < 0.25'
sec "Перезагрузки нод за неделю (аптайм в сутках)" q 'max by (instance) ((time() - node_boot_time_seconds) / 86400)'

sec "Поды не в Running/Succeeded" kubectl get pods -A --field-selector=status.phase!=Running,status.phase!=Succeeded
sec "Перезапуски контейнеров за 7 суток (топ)" q 'topk(10, sum by (exported_namespace, exported_pod, exported_container) (increase(kube_pod_container_status_restarts_total[7d])) > 0)'
sec "OOMKilled за 7 суток" q 'sum by (exported_namespace, exported_pod, exported_container) (max_over_time(kube_pod_container_status_last_terminated_reason{reason="OOMKilled"}[7d])) > 0'
sec "PVC не Bound" q 'max by (exported_namespace, persistentvolumeclaim, phase) (kube_persistentvolumeclaim_status_phase{phase!="Bound"}) == 1'
sec "Job'ы с ошибками (сейчас)" q 'max by (exported_namespace, job_name) (kube_job_status_failed) > 0'
sec "CronJob: сколько часов назад был последний успех" q 'max by (exported_namespace, cronjob) ((time() - kube_cronjob_status_last_successful_time) / 3600)'
sec "Warning-события (последние)" bash -c "kubectl get events -A --field-selector type=Warning --sort-by=.lastTimestamp | tail -n 25"
sec "Цели сбора метрик с up==0" q 'up == 0'

sec "ZFS: здоровье пулов (0 = ONLINE, 1 DEGRADED, 2 FAULTED, 3 OFFLINE, 4 UNAVAIL, 5 REMOVED, 6 SUSPENDED)" q 'max by (pool) (zfs_pool_health)'
sec "ZFS: заполненность пула, доля" q 'max by (pool) (zfs_pool_allocated_bytes / zfs_pool_size_bytes)'
sec "ZFS: прирост занятого места за 7 суток, байт" q 'max by (pool) (zfs_pool_allocated_bytes - zfs_pool_allocated_bytes offset 7d)'
sec "SMART: диски с неуспешным статусом (== 0)" q 'max by (device) (smartctl_device_smart_status) == 0'
sec "SMART: макс. температура дисков за 7 суток, °C" q 'max by (device) (max_over_time(smartctl_device_temperature{temperature_type="current"}[7d]))'

sec "Longhorn: тома не healthy (1=healthy 2=degraded 3=faulted)" q 'max by (volume, node) (longhorn_volume_robustness) > 1'
sec "Longhorn: занято на дисках нод, доля" q 'max by (node) (longhorn_node_storage_usage_bytes / longhorn_node_storage_capacity_bytes)'
sec "PostgreSQL (CNPG): экземпляры не up" q 'cnpg_collector_up == 0'

sec "Сертификаты cert-manager: осталось суток (< 30)" q 'min by (exported_namespace, name) ((certmanager_certificate_expiration_timestamp_seconds - time()) / 86400) < 30'
sec "Сертификаты cert-manager: не Ready" q 'max by (exported_namespace, name) (certmanager_certificate_ready_status{condition="False"}) == 1'
sec "Публичные адреса: недоступность за 7 суток (доля успешных проб < 99.9%)" q 'avg by (instance) (avg_over_time(probe_success[7d])) < 0.999'
sec "Публичные адреса: осталось суток до конца TLS-сертификата (< 30)" q 'min by (instance) ((probe_ssl_earliest_cert_expiry - time()) / 86400) < 30'
