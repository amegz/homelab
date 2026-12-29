#!/usr/bin/env python3
"""Генератор дашбордов и алертов Grafana для виртуализации (KubeVirt + CDI).

Запуск: python3 -I apps/kubevirt/dashboards.py  -> пишет dashboards.yaml и alerts.yaml рядом.
Манифесты лежат в namespace kubevirt (сами ВМки живут в namespace vms, CDI — в cdi), папка Grafana f-virt.

Метрики: job kubevirt-prometheus-metrics (virt-api/controller/handler/operator/exportproxy, kubevirt_vmi_*),
job cdi-prometheus-metrics, kube-state-metrics (у них метки namespace/pod перезаписаны: настоящие — exported_*).
Важно: у метрик ВМок метка `namespace` = "kubevirt" (где живёт сборщик), настоящий namespace ВМки — `exported_namespace`.
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../monitoring/dashgen"))
from dash import *  # noqa: E402,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "kubevirt", "f-virt"
KV = 'job="kubevirt-prometheus-metrics"'
CDI = 'job="cdi-prometheus-metrics"'
RI = "$__rate_interval"

HEADER = """Дашборды и алерты виртуализации (KubeVirt, CDI). Сгенерировано apps/kubevirt/dashboards.py — НЕ ПРАВИТЬ РУКАМИ.
Пересоздать: python3 -I apps/kubevirt/dashboards.py. Применяет apps/monitoring/dashboards.sh."""


# ---------------------------------------------------------------- 1. KubeVirt: обзор
def overview():
    d = Dash("KubeVirt: обзор", "virt-overview", tags=["virt", "kubevirt"],
             description="Компоненты KubeVirt и CDI, ВМ по фазам, миграции, очереди контроллеров, запросы к API, импорты дисков.")
    d.row("Сводка")
    ready = [
        ("virt-api", "kubevirt_virt_api_ready_status",
         "Готовность virt-api: точка входа API ВМок (подключение консоли, VNC, подмена webhook'ов). DOWN — нельзя создавать и менять ВМки."),
        ("virt-controller", "kubevirt_virt_controller_ready_status",
         "Готовность virt-controller: запускает и ведёт ВМки (VMI, миграции, снимки). DOWN — новые ВМки не стартуют, работающие продолжают."),
        ("virt-handler", "kubevirt_virt_handler_ready_status",
         "Готовность virt-handler (DaemonSet, на nas): управляет libvirt/QEMU на ноде. DOWN — ВМки на ноде не управляются и не метрятся."),
        ("virt-operator", "kubevirt_virt_operator_ready_status",
         "Готовность virt-operator: ставит и обновляет компоненты KubeVirt. DOWN — не критично для работающих ВМок."),
        ("CDI", "kubevirt_cdi_cr_ready",
         "Готовность CDI (импорт и клонирование дисков, DataVolume): 1 — CR готов. DOWN — диски ВМок не импортируются."),
    ]
    for title, metric, desc in ready:
        d.add(stat(title, f"min({metric}) or vector(0)", unit="none", description=desc,
                   thresholds=steps((1, GOOD), base=CRIT), mappings=up_down_map(), graph=False, color_mode="background"),
              w=4, h=4)
    d.add(stat("ВМ работают", 'count(kubevirt_vmi_info{phase="running"}) or vector(0)', unit="none", decimals=0,
               description="Число VMI в фазе running. Само по себе 0 — не авария (ВМки запускаются по желанию)."),
          w=4, h=4)

    d.row("Компоненты")
    d.add(state_timeline("Готовность компонентов", [
        ("kubevirt_virt_api_ready_status", "virt-api"),
        ("kubevirt_virt_controller_ready_status", "virt-controller"),
        ("kubevirt_virt_handler_ready_status", "virt-handler"),
        ("kubevirt_virt_operator_ready_status", "virt-operator"),
        ("kubevirt_cdi_cr_ready", "CDI"),
    ], description="Готовность каждого компонента во времени. Красные полосы — компонент не готов; пробелы — метрик не было (под перезапускался).",
        mappings=up_down_map("Готов", "Не готов")), w=12, h=7)
    d.add(bargauge("Рестарты за 24 часа",
                   'sort_desc(sum by (exported_pod)(increase(kube_pod_container_status_restarts_total{exported_namespace=~"kubevirt|cdi"}[24h])))',
                   unit="none", legend="{{exported_pod}}", decimals=0, thresholds=steps((3, WARN), (10, CRIT)), maxv=20,
                   description="Перезапуски контейнеров kubevirt/cdi за сутки. Частые рестарты virt-controller/virt-operator/cdi — обычно потеря "
                               "leader election при таймаутах etcd на m. Больше 3 — жёлтое, больше 10 — красное."),
          w=12, h=7)

    d.row("ВМ и миграции")
    d.add(timeseries("ВМ по фазам", [('count by (phase)(kubevirt_vmi_info)', "{{phase}}")], unit="none", decimals=0, stack=True,
                     colors=False, legend="table",
                     description="Число VMI по фазам (running, pending, scheduling, failed…). Плохо: pending/scheduling дольше нескольких минут, failed."),
          w=12, h=7)
    d.add(timeseries("Миграции по фазам", [
        ("sum(kubevirt_vmi_migrations_in_scheduling_phase)", "планирование"),
        ("sum(kubevirt_vmi_migrations_in_pending_phase)", "ожидание"),
        ("sum(kubevirt_vmi_migrations_in_running_phase)", "идут"),
        ("sum(kubevirt_vmi_migrations_in_unset_phase)", "без фазы"),
    ], unit="none", decimals=0, description="Миграции ВМок по фазам. Нод для живой миграции одна (nas), диски RWO — ВМки сейчас "
                                              "мигрировать некуда, ожидаем нули. Зависшие pending/running — проблема."),
          w=12, h=7)

    d.row("Контроллеры и API")
    d.add(timeseries("Глубина очередей", [
        ("sum by (container)(kubevirt_workqueue_depth)", "{{container}}")],
        unit="none", decimals=0, colors=False, legend="table",
        description="Сколько ключей ждёт обработки в очередях контроллеров. Постоянно >0 — контроллер не успевает."),
        w=8, h=7)
    d.add(timeseries("Повторы обработки, /мин", [
        (f"sum by (container)(rate(kubevirt_workqueue_retries_total[{RI}]))*60", "{{container}}")],
        unit="short", decimals=1, colors=False, legend="table",
        description="Сколько раз в минуту контроллер повторяет обработку после ошибки/«ещё не готово». У virt-operator сейчас сотни в минуту: "
                    "он без конца пересоздаёт instancetypes/preferences (автодеплой выключен). Норма — единицы."),
        w=8, h=7)
    d.add(timeseries("Ожидание в очереди, p95", [
        (f"histogram_quantile(0.95, sum by (le,container)(rate(kubevirt_workqueue_queue_duration_seconds_bucket[{RI}])))", "{{container}}")],
        unit="s", colors=False, legend="table",
        description="95-й перцентиль времени, которое ключ ждёт в очереди до обработки. Рост — контроллер перегружен (m тесный по CPU)."),
        w=8, h=7)
    d.add(timeseries("Запросы к API-серверу по кодам", [
        (f'sum by (code)(rate(kubevirt_rest_client_requests_total[{RI}]))', "{{code}}")],
        unit="reqps", colors=False, legend="table",
        description="Запросы компонентов KubeVirt к kube-apiserver по HTTP-кодам. 5xx и <error> — проблемы API/etcd (плохо), "
                    "404/409 у virt-operator — норма (он проверяет и пересоздаёт объекты)."),
        w=12, h=7)
    d.add(timeseries("Задержка запросов к API, p95", [
        (f"histogram_quantile(0.95, sum by (le,container)(rate(kubevirt_rest_client_request_latency_seconds_bucket[{RI}])))", "{{container}}")],
        unit="s", colors=False, legend="table",
        description="p95 времени ответа kube-apiserver компонентам KubeVirt. Секунды — etcd на m тормозит (отсюда потери leader election)."),
        w=12, h=7)

    d.row("CDI: импорт дисков")
    d.add(timeseries("Reconcile CDI по результатам", [
        (f'sum by (result)(rate(controller_runtime_reconcile_total{{{CDI}}}[{RI}]))', "{{result}}")],
        unit="ops", colors=False, legend="table",
        description="Обработки контроллеров CDI (импорт, клон, загрузка) по результату: success, requeue, error. Вне импорта почти всегда около нуля."),
        w=8, h=7)
    d.add(timeseries("Ошибки reconcile CDI", [
        (f'sum(rate(controller_runtime_reconcile_errors_total{{{CDI}}}[{RI}]))', "ошибки"),
        (f'sum(rate(controller_runtime_terminal_reconcile_errors_total{{{CDI}}}[{RI}]))', "терминальные")],
        unit="ops", description="Ошибки контроллеров CDI. Терминальные — CDI сдался (импорт не пойдёт без вмешательства). Должно быть 0."),
        w=8, h=7)
    d.add(timeseries("DataVolume и очереди CDI", [
        (f'sum(kubevirt_cdi_datavolume_pending)', "DataVolume ждут default StorageClass"),
        (f'sum(workqueue_depth{{{CDI}}})', "очереди CDI")],
        unit="none", decimals=0,
        description="DataVolume, которые ждут настройки default StorageClass (kubevirt_cdi_datavolume_pending), и суммарная глубина очередей CDI. Должно быть 0."),
        w=8, h=7)
    return d


# ---------------------------------------------------------------- 2. Виртуальные машины
def vms():
    F = 'exported_namespace=~"$ns",name=~"$vm"'
    d = Dash("Виртуальные машины", "virt-vms", tags=["virt", "kubevirt"],
             variables=[var_query("ns", "Namespace", "label_values(kubevirt_vm_info, exported_namespace)"),
                        var_query("vm", "ВМ", 'label_values(kubevirt_vm_info{exported_namespace=~"$ns"}, name)')],
             description="Загрузка, память, диск, сеть и состояние виртуальных машин KubeVirt. Переменные: namespace и ВМ.")
    vcpus = f"count(count by (exported_namespace,name,id)(kubevirt_vmi_vcpu_seconds_total{{{F}}}))"

    d.row("Сводка")
    d.add(stat("ВМ работают", f'count(kubevirt_vmi_info{{{F},phase="running"}}) or vector(0)', unit="none", decimals=0,
               description="Число выбранных ВМок в фазе running."), w=4, h=4)
    d.add(stat("ВМ с ошибкой", f'count(kubevirt_vm_info{{{F},status_group="error"}}) or vector(0)', unit="none", decimals=0,
               thresholds=steps((1, CRIT)), graph=False, color_mode="background",
               description="ВМки в статусе-ошибке (ErrorUnschedulable, CrashLoopBackOff, DataVolumeError и т.п.). Должно быть 0."),
          w=4, h=4)
    d.add(stat("vCPU", f"{vcpus} or vector(0)", unit="none", decimals=0, graph=False,
               description="Сколько виртуальных процессоров у выбранных работающих ВМок."), w=4, h=4)
    d.add(stat("CPU ВМ", f"100 * sum(rate(kubevirt_vmi_cpu_usage_seconds_total{{{F}}}[{RI}])) / {vcpus}", unit="percent", decimals=1,
               thresholds=steps((70, WARN), (90, CRIT)),
               description="Загрузка vCPU выбранных ВМок, % от их vCPU. Устойчиво выше 90% — ВМке не хватает ядер."), w=4, h=4)
    d.add(stat("Память гостей",
               f"100 * (1 - sum(kubevirt_vmi_memory_usable_bytes{{{F}}}) / sum(kubevirt_vmi_memory_available_bytes{{{F}}}))",
               unit="percent", decimals=0, thresholds=steps((80, WARN), (92, CRIT)),
               description="Занятая память гостя, % (available - usable: кэш считается свободным). Нужен гостевой агент/balloon; выше 92% — своп и тормоза."),
          w=4, h=4)
    d.add(stat("Сеть ВМ", f"sum(rate(kubevirt_vmi_network_receive_bytes_total{{{F}}}[{RI}])) + sum(rate(kubevirt_vmi_network_transmit_bytes_total{{{F}}}[{RI}]))",
               unit="Bps", decimals=1, description="Суммарный трафик (приём + передача) выбранных ВМок."), w=4, h=4)

    d.row("Состояние")
    expr = " or ".join(
        f'max by (exported_namespace,name)(kubevirt_vm_info{{{F},status_group="{g}"}})*{n}' for g, n in
        [("running", 5), ("migrating", 4), ("starting", 3), ("non_running", 2), ("error", 1)])
    maps = [{"type": "value", "options": {
        "1": {"text": "Ошибка", "color": CRIT, "index": 0},
        "2": {"text": "Остановлена", "color": NEUTRAL, "index": 1},
        "3": {"text": "Запускается", "color": WARN, "index": 2},
        "4": {"text": "Миграция", "color": CAT[0], "index": 3},
        "5": {"text": "Работает", "color": GOOD, "index": 4}}}]
    d.add(state_timeline("Состояние ВМ во времени", [(expr, "{{exported_namespace}}/{{name}}")], mappings=maps,
                         description="Статус каждой ВМки (kubevirt_vm_info.status_group): работает, запускается, миграция, остановлена, ошибка. "
                                     "Красное — VM в ошибке; жёлтое долго — не может запуститься."), w=24, h=4)

    d.row("CPU")
    d.add(timeseries("CPU по ВМ", [(f"sum by (name)(rate(kubevirt_vmi_cpu_usage_seconds_total{{{F}}}[{RI}]))", "{{name}}")],
                     unit="short", decimals=2, colors=False, legend="table",
                     description="Сколько ядер хоста использует каждая ВМка (1.0 = одно ядро целиком). Сравнивайте с числом vCPU."),
          w=12, h=7)
    d.add(timeseries("vCPU: ожидание и очередь", [
        (f"avg(rate(kubevirt_vmi_vcpu_wait_seconds_total{{{F}}}[{RI}]))", "ожидание ввода-вывода"),
        (f"avg(rate(kubevirt_vmi_vcpu_delay_seconds_total{{{F}}}[{RI}]))", "очередь на хосте (steal)")],
        unit="percentunit", decimals=1,
        description="Доля времени, которую vCPU ждёт: wait — ввода-вывода, delay — очереди планировщика хоста (аналог steal). "
                    "Постоянные >10% delay — хост nas перегружен (Plex, ZFS…)."),
          w=12, h=7)

    d.row("Память")
    d.add(timeseries("Память гостя", [
        (f"sum(kubevirt_vmi_memory_domain_bytes{{{F}}})", "выделено"),
        (f"sum(kubevirt_vmi_memory_available_bytes{{{F}}} - kubevirt_vmi_memory_usable_bytes{{{F}}})", "занято гостем"),
        (f"sum(kubevirt_vmi_memory_resident_bytes{{{F}}})", "RSS QEMU на хосте")],
        unit="bytes", decimals=1,
        description="Память выбранных ВМок: выделено, занято внутри гостя и реально резидентно на хосте (RSS QEMU). "
                    "RSS заметно больше «занято» — гость держит кэш."),
          w=12, h=7)
    d.add(timeseries("Заполнение памяти по ВМ", [
        (f"100 * (1 - kubevirt_vmi_memory_usable_bytes{{{F}}} / kubevirt_vmi_memory_available_bytes{{{F}}})", "{{name}}")],
        unit="percent", decimals=0, minv=0, maxv=100, colors=False, legend="table", thresholds=steps((80, WARN), (92, CRIT)),
        threshold_line=True, description="Занятая память гостя, % по каждой ВМке. Выше 92% — гостю тесно."),
          w=12, h=7)

    d.row("Диск")
    d.add(timeseries("IOPS", [
        (f"sum(rate(kubevirt_vmi_storage_iops_read_total{{{F}}}[{RI}]))", "чтение"),
        (f"sum(rate(kubevirt_vmi_storage_iops_write_total{{{F}}}[{RI}]))", "запись")],
        unit="iops", decimals=1,
        description="Операции чтения/записи в секунду на всех дисках выбранных ВМок (включая cloud-init диск)."), w=8, h=7)
    d.add(timeseries("Пропускная способность диска", [
        (f"sum(rate(kubevirt_vmi_storage_read_traffic_bytes_total{{{F}}}[{RI}]))", "чтение"),
        (f"sum(rate(kubevirt_vmi_storage_write_traffic_bytes_total{{{F}}}[{RI}]))", "запись")],
        unit="Bps", decimals=1, description="Трафик чтения и записи на диски выбранных ВМок."), w=8, h=7)
    d.add(timeseries("Латентность диска", [
        (f"sum(rate(kubevirt_vmi_storage_read_times_seconds_total{{{F}}}[{RI}])) / sum(rate(kubevirt_vmi_storage_iops_read_total{{{F}}}[{RI}]))", "чтение"),
        (f"sum(rate(kubevirt_vmi_storage_write_times_seconds_total{{{F}}}[{RI}])) / sum(rate(kubevirt_vmi_storage_iops_write_total{{{F}}}[{RI}]))", "запись")],
        unit="s", decimals=2,
        description="Среднее время одной операции (время / число операций). Плохо: запись дольше десятков мс — диск Longhorn/ZFS перегружен. "
                    "Без нагрузки график пустой (нет операций)."), w=8, h=7)

    d.row("Сеть")
    d.add(timeseries("Трафик ВМ", [
        (f"sum(rate(kubevirt_vmi_network_receive_bytes_total{{{F}}}[{RI}]))", "приём"),
        (f"sum(rate(kubevirt_vmi_network_transmit_bytes_total{{{F}}}[{RI}]))", "передача")],
        unit="Bps", decimals=1, description="Сетевой трафик выбранных ВМок (все интерфейсы)."), w=12, h=7)
    d.add(timeseries("Ошибки и потери пакетов", [
        (f"sum(rate(kubevirt_vmi_network_receive_errors_total{{{F}}}[{RI}]))", "ошибки приёма"),
        (f"sum(rate(kubevirt_vmi_network_transmit_errors_total{{{F}}}[{RI}]))", "ошибки передачи"),
        (f"sum(rate(kubevirt_vmi_network_receive_packets_dropped_total{{{F}}}[{RI}]))", "потери при приёме"),
        (f"sum(rate(kubevirt_vmi_network_transmit_packets_dropped_total{{{F}}}[{RI}]))", "потери при передаче")],
        unit="pps", decimals=2, description="Ошибки и отброшенные пакеты интерфейсов ВМок. Должно быть 0; постоянные значения — проблема моста/CNI."),
          w=12, h=7)

    d.row("ВМки")
    d.add(table("Работающие ВМки", [(f"kubevirt_vmi_info{{{F}}}", "")],
                description="VMI с нодой, типом и фазой. outdated=true — запущена на старом virt-launcher (нужен перезапуск после обновления KubeVirt).",
                hide=("Time", "__name__", "Value", "cluster", "container", "endpoint", "instance", "job", "namespace", "pod",
                      "prometheus", "service", "guest_os_machine"),
                rename={"exported_namespace": "Namespace", "name": "ВМ", "node": "Нода", "phase": "Фаза",
                        "instance_type": "Тип", "vmi_pod": "Под", "evictable": "Можно выселить", "outdated": "Устарела"},
                sort_by="ВМ", desc=False), w=24, h=6)
    return d


# ---------------------------------------------------------------- алерты
def alerts():
    r = []
    # доступность компонентов. absent(метрика == 1) срабатывает и когда под пропал, и когда он «не готов» (ready_status = 0)
    r.append(alert("virt-api-down", "KubeVirt: virt-api недоступен", 'absent(kubevirt_virt_api_ready_status == 1)', "5m", "warning",
                   "KubeVirt: virt-api не готов или пропал",
                   "Без virt-api нельзя создавать/менять ВМки, не работают консоль и VNC; работающие ВМки продолжают жить. "
                   "Что делать: kubectl -n kubevirt get pods -l kubevirt.io=virt-api; kubectl -n kubevirt logs deploy/virt-api; "
                   "частая причина — рестарт из-за таймаутов etcd на m."))
    r.append(alert("virt-controller-down", "KubeVirt: virt-controller недоступен", 'absent(kubevirt_virt_controller_ready_status == 1)', "5m",
                   "critical", "KubeVirt: virt-controller не готов или пропал",
                   "Без virt-controller ВМки не запускаются, не останавливаются и не мигрируют. "
                   "Что делать: kubectl -n kubevirt get pods -l kubevirt.io=virt-controller; kubectl -n kubevirt logs deploy/virt-controller --previous "
                   "(ищите «leaderelection lost» — тогда виноват etcd на m)."))
    r.append(alert("virt-handler-down", "KubeVirt: virt-handler на nas не Ready",
                   'kube_daemonset_status_number_ready{exported_namespace="kubevirt",daemonset="virt-handler"} < '
                   'kube_daemonset_status_desired_number_scheduled{exported_namespace="kubevirt",daemonset="virt-handler"} '
                   'or absent(kubevirt_virt_handler_ready_status == 1)',
                   "10m", "critical", "KubeVirt: virt-handler на nas не Ready",
                   "Без virt-handler ВМки на nas не управляются (старт, остановка, метрики). for=10m: nas иногда перезагружают планово. "
                   "Что делать: kubectl -n kubevirt get ds virt-handler; kubectl -n kubevirt describe pod -l kubevirt.io=virt-handler; "
                   "проверьте саму ноду nas (talosctl -n 192.0.2.10 health)."))
    r.append(alert("virt-operator-down", "KubeVirt: virt-operator недоступен", 'absent(kubevirt_virt_operator_ready_status == 1)', "5m", "warning",
                   "KubeVirt: virt-operator не готов или пропал",
                   "Оператор нужен для обновления и самолечения компонентов KubeVirt; на работающие ВМки не влияет. "
                   "Что делать: kubectl -n kubevirt get pods -l kubevirt.io=virt-operator; kubectl -n kubevirt logs deploy/virt-operator."))
    r.append(alert("cdi-not-ready", "CDI: не готов", 'absent(kubevirt_cdi_cr_ready == 1)', "10m", "warning",
                   "CDI не готов или пропал",
                   "Без CDI не импортируются и не клонируются диски (DataVolume зависнут). "
                   "Что делать: kubectl -n cdi get pods; kubectl get cdi -o yaml (условия); kubectl -n cdi logs deploy/cdi-deployment."))
    # ВМки
    r.append(alert("vmi-stuck-starting", "ВМ зависла при запуске",
                   'kubevirt_vmi_info{phase=~"pending|scheduling|scheduled"} == 1', "15m", "warning",
                   "ВМ {{ $labels.exported_namespace }}/{{ $labels.name }} застряла в фазе {{ $labels.phase }}",
                   "VMI не доходит до Running больше 15 минут. Что делать: kubectl -n <ns> describe vmi <имя> (события); "
                   "kubectl -n <ns> get pod -l kubevirt.io=virt-launcher; частые причины — нет ресурсов на nas, PVC не привязан, нет KVM/типа u1/o1."))
    r.append(alert("vm-running-not-ready", "ВМ в Running, но не Ready",
                   'kube_pod_status_ready{exported_pod=~"virt-launcher-.*",condition="false"} == 1 '
                   'and on(exported_namespace,exported_pod) kube_pod_status_phase{phase="Running"} == 1',
                   "15m", "warning", "ВМ в {{ $labels.exported_namespace }} не Ready (под {{ $labels.exported_pod }})",
                   "Под virt-launcher работает, но ВМка не отвечает как готовая (гость завис, не стартует ОС или не отвечает гостевой агент). "
                   "Что делать: virtctl console / VNC в панели vms.example.com; kubectl -n <ns> get vmi; перезапуск — virtctl restart <ВМ>."))
    r.append(alert("vm-error-status", "ВМ в состоянии ошибки",
                   'kubevirt_vm_info{status_group="error"} == 1 or kubevirt_vmi_info{phase="failed"} == 1', "10m", "warning",
                   "ВМ {{ $labels.exported_namespace }}/{{ $labels.name }} в ошибке (статус {{ $labels.status }}{{ $labels.phase }})",
                   "ВМка в ошибочном статусе (ErrorUnschedulable, CrashLoopBackOff, DataVolumeError…) или VMI упала (failed). "
                   "Что делать: kubectl -n <ns> get vm <имя> -o yaml (status.conditions); kubectl -n <ns> describe vmi <имя>."))
    r.append(alert("vmi-migration-failed", "Миграция ВМ не удалась", 'kubevirt_vmi_migration_failed == 1', "1m", "warning",
                   "Не удалась миграция ВМ {{ $labels.exported_namespace }}/{{ $labels.name }}",
                   "Живая миграция завершилась ошибкой (метрика появляется только после первой миграции). "
                   "Что делать: kubectl -n <ns> get vmim; kubectl -n <ns> describe vmim <имя>; в кластере одна нода с KVM и диски RWO — миграция обычно невозможна."))
    # CDI
    r.append(alert("cdi-import-failed", "CDI: импорт диска падает",
                   'increase(kube_pod_container_status_restarts_total{exported_pod=~"importer-.*"}[30m]) > 2 '
                   'or kube_pod_status_phase{exported_pod=~"importer-.*",phase="Failed"} == 1 '
                   'or sum by (controller)(increase(controller_runtime_reconcile_errors_total{job="cdi-prometheus-metrics",controller=~".*import.*"}[15m])) > 5',
                   "5m", "warning", "CDI: сбои импорта диска ({{ $labels.exported_pod }}{{ $labels.controller }})",
                   "Importer-под перезапускается/упал или контроллер импорта CDI сыплет ошибками. "
                   "Что делать: kubectl -n <ns> get dv,pods | grep importer; kubectl -n <ns> logs <importer-под>; kubectl -n cdi logs deploy/cdi-deployment; "
                   "проверьте URL образа и место в StorageClass."))
    r.append(alert("cdi-import-stuck", "CDI: импорт диска завис",
                   'kube_pod_status_phase{exported_pod=~"importer-.*",phase="Pending"} == 1 '
                   'or (time() - kube_pod_start_time{exported_pod=~"importer-.*"}) > 10800',
                   "30m", "warning", "CDI: importer {{ $labels.exported_pod }} завис (Pending или идёт больше 3 часов)",
                   "Под импорта не стартует (нет PVC/ресурсов) или копирует подозрительно долго. "
                   "Что делать: kubectl -n <ns> describe pod <importer-под>; kubectl -n <ns> get dv; проверьте PVC и скорость источника."))
    return r


def main():
    docs = [overview().manifest(NS, FOLDER), vms().manifest(NS, FOLDER)]
    write_yaml(os.path.join(HERE, "dashboards.yaml"), docs, header=HEADER)
    write_yaml(os.path.join(HERE, "alerts.yaml"), [rule_group_manifest("kubevirt-alerts", NS, FOLDER, alerts())], header=HEADER)


if __name__ == "__main__":
    main()
