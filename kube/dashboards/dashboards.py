#!/usr/bin/env python3
"""Дашборды и алерты Grafana для базового кластера Kubernetes (ноды, поды, control plane).

Запуск: python3 -I kube/dashboards/dashboards.py  -> пишет dashboards.yaml и alerts.yaml рядом.
Папка Grafana: f-cluster; namespace манифестов: monitoring (рядом с Grafana, так как у компонента нет своего ns).
Источники: node-exporter (job prometheus-node-exporter), cAdvisor, kubelet, kube-state-metrics, etcd, kube-apiserver,
kube-scheduler, kube-controller-manager.

Особенности данных (проверено на проде 04.11):
- у node-exporter instance = IP:9100, имя ноды берём из node_uname_info{nodename} (join по instance);
- у kube-state-metrics namespace/pod объекта лежат в exported_namespace/exported_pod (namespace/pod = сам под KSM);
- у cAdvisor и kubelet instance = имя ноды, namespace/pod настоящие; их собирают только m и n3 (nas не скрейпится).
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../../apps/monitoring/dashgen"))
from dash import *  # noqa: E402,F401,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "monitoring", "f-cluster"
HEADER = """Дашборды и правила алертов базового кластера (ноды, поды и namespace, control plane); папка Grafana f-cluster.
СГЕНЕРИРОВАНО kube/dashboards/dashboards.py (python3 -I kube/dashboards/dashboards.py) — руками не править.
Применяет apps/monitoring/dashboards.sh."""

NODE_COLORS = {"m": CAT[0], "n3": CAT[1], "nas": CAT[2]}      # одна нода = один цвет на всех графиках
FS_EXCL = 'fstype!~"tmpfs|overlay|squashfs|rootfs|devtmpfs|ramfs"'
FS_EXCL_ZFS = 'fstype!~"tmpfs|overlay|squashfs|rootfs|devtmpfs|ramfs|zfs"'     # ZFS tank — зона другого владельца


def nj(expr, var=True):
    """Добавляет имя ноды (nodename) к метрикам node-exporter. С var=True фильтрует по переменной $node."""
    flt = '{nodename=~"$node"}' if var else ""
    return f"({expr}) * on(instance) group_left(nodename) node_uname_info{flt}"


def node_overrides(neg_regex=None):
    """Цвета серий по именам нод (legend начинается с имени ноды); neg_regex — серии, рисуемые вниз (передача, запись)."""
    ov = [{"matcher": {"id": "byRegexp", "options": f"^{n}( .*)?$"},
           "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": c}}]} for n, c in NODE_COLORS.items()]
    if neg_regex:
        ov.append({"matcher": {"id": "byRegexp", "options": neg_regex},
                   "properties": [{"id": "custom.transform", "value": "negative-Y"}]})
    return ov


def ts_nodes(title, series, unit, description, neg_regex=None, **kw):
    """График «серия на ноду»: цвета по нодам, легенда списком."""
    p = timeseries(title, series, unit=unit, description=description, colors=False, **kw)
    p["fieldConfig"]["overrides"] = node_overrides(neg_regex)
    return p


def status_overrides(mapping):
    return [{"matcher": {"id": "byName", "options": n},
             "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": c}}]} for n, c in mapping.items()]


def set_legend(panel, legend, ref=0):
    panel["targets"][ref]["legendFormat"] = legend
    return panel


# ======================================================================= Ноды
def dash_nodes():
    d = Dash("Ноды", "k8s-nodes", tags=["cluster", "nodes"],
             description="Три ноды кластера (m — control plane и почта, n3 — GitLab, nas — дом): процессор, память, давление, диски, сеть.",
             variables=[var_query("node", "Нода", "label_values(node_uname_info, nodename)")])
    cpu = '100 * (1 - avg by (instance)(rate(node_cpu_seconds_total{mode="idle"}[$__rate_interval])))'
    memused = "100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)"
    var_used = '100 * (1 - node_filesystem_avail_bytes{mountpoint="/var"} / node_filesystem_size_bytes{mountpoint="/var"})'
    psi = lambda kind: f"100 * avg by (instance)(rate(node_pressure_{kind}_waiting_seconds_total[$__rate_interval]))"  # noqa: E731

    d.row("Сводка")
    d.add(stat("Состояние нод",
               'clamp_max(count(kube_node_status_condition{condition="Ready",status="true"} == 0) or vector(0), 1)',
               unit="none", mappings=ok_problem_map("ВСЕ READY", "ЕСТЬ НЕ READY"), graph=False, instant=True,
               thresholds=steps((1, CRIT)),
               description="Статус Ready всех нод по данным kube-state-metrics. ПРОБЛЕМА — хотя бы одна нода не Ready "
                           "(перезагрузка, обрыв сети, остановлен kubelet). Плановые перезагрузки nas и n3 допустимы."),
          w=4, h=4)
    d.add(set_legend(stat("Процессор, %", nj(cpu), unit="percent", decimals=0, thresholds=steps((70, WARN), (90, CRIT)),
                          description="Загрузка CPU каждой ноды (100% − простой). Плохо: устойчиво выше 90%. "
                                      "На m всего 2 vCPU — ей и 60–70% уже тесно."), "{{nodename}}"), w=4, h=4)
    d.add(set_legend(stat("Память занята, %", nj(memused), unit="percent", decimals=0,
                          thresholds=steps((85, WARN), (92, CRIT)),
                          description="Доля памяти, которую нельзя освободить (100% − MemAvailable; кэш файлов считается свободным). "
                                      "Плохо: выше 92% — ядро начнёт убивать процессы (OOM). Свопа нет."), "{{nodename}}"), w=4, h=4)
    d.add(set_legend(stat("Диск /var, %", nj(var_used), unit="percent", decimals=0, thresholds=steps((85, WARN), (92, CRIT)),
                          description="Заполнение системного раздела /var каждой ноды (контейнеры, образы, логи, etcd на m). "
                                      "Плохо: выше 85% — чистить образы/логи; выше 92% — срочно."), "{{nodename}}"), w=4, h=4)
    d.add(set_legend(stat("Давление CPU (PSI), %", nj(psi("cpu")), unit="percent", decimals=0,
                          thresholds=steps((40, WARN), (60, CRIT)),
                          description="Доля времени, когда хотя бы одна задача ждала процессор (PSI some). "
                                      "У m в норме ~20% (2 vCPU, тесно). Плохо: устойчиво выше 60% — всё тормозит."), "{{nodename}}"), w=4, h=4)
    d.add(set_legend(stat("Аптайм", nj("time() - node_boot_time_seconds"), unit="s", decimals=1,
                          thresholds=inv_steps((600, WARN), (3600, GOOD)), graph=False, instant=True,
                          description="Время с последней загрузки ноды. Красный — меньше 10 минут (только что перезагрузилась), "
                                      "жёлтый — меньше часа."), "{{nodename}}"), w=4, h=4)

    d.row("Процессор, нагрузка и память")
    d.add(ts_nodes("Процессор, %", [(nj(cpu), "{{nodename}}")], "percent",
                   "Загрузка CPU по нодам. Плохо: устойчиво выше 90%; всплески при сборке/бэкапах — норма.",
                   minv=0, maxv=100, decimals=0), w=8, h=8)
    d.add(ts_nodes("Нагрузка на ядро (load1)",
                   [(nj('node_load1 / on(instance) count by (instance)(node_cpu_seconds_total{mode="idle"})'), "{{nodename}}")],
                   "short", "Load average за 1 минуту, делённый на число ядер. 1 = все ядра заняты, выше 2 — очередь на процессор "
                            "(на m такое бывает из-за etcd и apiserver).", minv=0, decimals=2,
                   thresholds=steps((1, WARN), (2, CRIT)), threshold_line=True), w=8, h=8)
    d.add(ts_nodes("Память занята, %", [(nj(memused), "{{nodename}}")], "percent",
                   "Занятая память (без файлового кэша). Плохо: выше 92% — риск OOM-kill. На n3 (GitLab) обычно ~85%.",
                   minv=0, maxv=100, decimals=0, thresholds=steps((92, CRIT)), threshold_line=True), w=8, h=8)

    d.row("Давление ресурсов (PSI)")
    d.add(ts_nodes("PSI: процессор", [(nj(psi("cpu")), "{{nodename}}")], "percent",
                   "Доля времени, когда задачи ждали CPU. У m в норме 20–27%. Плохо: выше 60% устойчиво (алерт — 20 минут).",
                   minv=0, decimals=0, thresholds=steps((60, CRIT)), threshold_line=True), w=8, h=7)
    d.add(ts_nodes("PSI: память", [(nj(psi("memory")), "{{nodename}}")], "percent",
                   "Доля времени, когда задачи ждали память (рефолты, реклейм). В норме ≈0%. "
                   "Плохо: выше 15% устойчиво — не хватает памяти, скоро OOM.",
                   minv=0, decimals=1, thresholds=steps((15, CRIT)), threshold_line=True), w=8, h=7)
    d.add(ts_nodes("PSI: ввод-вывод", [(nj(psi("io")), "{{nodename}}")], "percent",
                   "Доля времени, когда задачи ждали диск. У m 10–30% (диск etcd медленный), у nas всплески при ZFS. "
                   "Плохо: выше 50% устойчиво.", minv=0, decimals=0, thresholds=steps((50, CRIT)), threshold_line=True),
          w=8, h=7)

    d.row("Файловые системы и датчики")
    fs = bargauge("Заполнение файловых систем, %",
                  nj(f"100 * (1 - node_filesystem_avail_bytes{{{FS_EXCL}}} / node_filesystem_size_bytes{{{FS_EXCL}}})"),
                  unit="percent", decimals=0, legend="{{nodename}} {{mountpoint}}: место",
                  thresholds=steps((85, WARN), (92, CRIT)), maxv=100,
                  description="Заполнение места и inode (только реальные ФС, без tmpfs/overlay). Плохо: выше 85% (алерт), "
                              "выше 92% — критично. tank (ZFS, 43 ТБ) — отдельная тема, см. дашборды хранилища.")
    fs["targets"].append(target(nj(f"100 * (1 - node_filesystem_files_free{{{FS_EXCL_ZFS}}} / node_filesystem_files{{{FS_EXCL_ZFS}}})"),
                                "{{nodename}} {{mountpoint}}: inode", ref="B", instant=True))
    d.add(fs, w=12, h=9)
    temps = timeseries("Температуры (nas)", [
        ('max(node_hwmon_temp_celsius{chip="platform_coretemp_0"})', "процессор (макс. по ядрам)"),
        ('max(node_hwmon_temp_celsius{chip="nvme_nvme0"})', "NVMe"),
        ('max(node_hwmon_temp_celsius{chip=~"i2c_0_0_005.*"})', "модули памяти (SPD)")], unit="celsius", decimals=0,
        description="Датчики есть только у nas (на m и n3 — виртуальные машины без датчиков). Плохо: процессор выше 85 °C, "
                    "NVMe выше 70 °C. Температуры дисков ZFS — на дашбордах SMART.", thresholds=steps((85, CRIT)))
    d.add(temps, w=12, h=9)

    d.row("Диски и сеть")
    d.add(ts_nodes("Диски: чтение и запись", [
        (nj('sum by (instance)(rate(node_disk_read_bytes_total{device=~"nvme.*|sd.*|vd.*"}[$__rate_interval]))'), "{{nodename}} чтение"),
        (nj('sum by (instance)(rate(node_disk_written_bytes_total{device=~"nvme.*|sd.*|vd.*"}[$__rate_interval]))'),
         "{{nodename}} запись")], "Bps",
        "Суммарная пропускная способность физических дисков ноды: чтение вверх, запись вниз. Всплески при бэкапах/scrub — норма.",
        neg_regex=".* запись$"), w=8, h=8)
    d.add(ts_nodes("Занятость самого загруженного диска, %", [
        (nj('100 * max by (instance)(rate(node_disk_io_time_seconds_total{device=~"nvme.*|sd.*|vd.*"}[$__rate_interval]))'),
         "{{nodename}}")], "percent",
        "Доля времени, когда самый занятый диск ноды обслуживал запросы (util). У m около 15% — это диск etcd. "
        "Плохо: близко к 100% устойчиво — диск насыщен.", minv=0, maxv=100, decimals=0), w=8, h=8)
    d.add(ts_nodes("Сеть: приём и передача", [
        (nj('sum by (instance)(rate(node_network_receive_bytes_total{device=~"enp.*|eth.*|ens.*"}[$__rate_interval]))'),
         "{{nodename}} приём"),
        (nj('sum by (instance)(rate(node_network_transmit_bytes_total{device=~"enp.*|eth.*|ens.*"}[$__rate_interval]))'),
         "{{nodename}} передача")], "Bps",
        "Трафик внешнего интерфейса ноды (enp/eth): приём вверх, передача вниз. Для nas — физический порт enp4s0 (мост br0 не учитывается дважды).",
        neg_regex=".* передача$"), w=8, h=8)
    return d


# ======================================================================= Поды и namespace
def dash_pods():
    d = Dash("Поды и namespace", "k8s-pods", tags=["cluster", "pods"],
             description="Ресурсы и состояние рабочих нагрузок по namespace: CPU/память, запросы против факта, рестарты, недоступные "
                         "Deployment/DaemonSet, PVC. Метрики использования (cAdvisor) собираются только с m и n3.",
             variables=[var_query("ns", "Namespace", "label_values(kube_pod_info, exported_namespace)")])
    cpu_ns = 'sum by (namespace)(rate(container_cpu_usage_seconds_total{container!="",namespace=~"$ns"}[$__rate_interval]))'
    mem_ns = 'sum by (namespace)(container_memory_working_set_bytes{container!="",namespace=~"$ns"})'
    cad = ' and on(node) (up{job="cadvisor"} == 1)'     # запросы считаем только на нодах, где есть данные cAdvisor
    ksm = 'exported_namespace=~"$ns"'

    d.row("Сводка")
    d.add(stat("Pod'ов Running", f'sum(kube_pod_status_phase{{phase="Running",{ksm}}})', unit="none", decimals=0,
               description="Сколько pod'ов сейчас в фазе Running (выбранные namespace)."), w=4, h=4)
    d.add(stat("Pending / Failed / Unknown", f'sum(kube_pod_status_phase{{phase=~"Pending|Failed|Unknown",{ksm}}})', unit="none",
               decimals=0, thresholds=steps((1, WARN), (5, CRIT)),
               description="Pod'ы, которые не запустились или упали. Pending дольше пары минут — не хватает ресурсов или не "
                           "тянется образ/том; Failed — остатки упавших pod'ов (describe, затем удалить)."), w=4, h=4)
    d.add(stat("Running, но не Ready",
               f'count(kube_pod_status_ready{{condition="false",{ksm}}} == 1 and on(uid) kube_pod_status_phase{{phase="Running"}} == 1) or vector(0)',
               unit="none", decimals=0, thresholds=steps((1, WARN), (3, CRIT)), instant=True, graph=False,
               description="Pod'ы запущены, но проба готовности не проходит — трафик на них не идёт. Плохо: дольше 15 минут (алерт)."),
          w=4, h=4)
    d.add(stat("Рестарты за час", f'sum(increase(kube_pod_container_status_restarts_total{{{ksm}}}[1h]))', unit="none", decimals=0,
               thresholds=steps((10, WARN), (30, CRIT)),
               description="Суммарное число перезапусков контейнеров за последний час. Сейчас фон создают операторы "
                           "(CDI, KubeVirt, VM, Grafana), теряющие lease из-за медленного etcd. Плохо: рост или один pod с 6+ рестартами в час."),
          w=4, h=4)
    d.add(stat("Недоступные Deployment/DaemonSet",
               f'(count(kube_deployment_status_replicas_unavailable{{{ksm}}} > 0) or vector(0)) + (count(kube_daemonset_status_number_unavailable{{{ksm}}} > 0) or vector(0))',
               unit="none", decimals=0, thresholds=steps((1, WARN), (2, CRIT)), instant=True, graph=False,
               description="Сколько Deployment и DaemonSet имеют недоступные реплики. 0 — всё в порядке. StatefulSet в кластере нет."),
          w=4, h=4)
    d.add(stat("PVC: макс. заполнение",
               'max(1 - kubelet_volume_stats_available_bytes{namespace=~"$ns"} / kubelet_volume_stats_capacity_bytes{namespace=~"$ns"})',
               unit="percentunit", decimals=0, thresholds=steps((0.85, WARN), (0.95, CRIT)),
               description="Самый заполненный том PVC (по данным kubelet; видны тома m и n3). Плохо: выше 85% — расширять, выше 95% — срочно."),
          w=4, h=4)

    d.row("Ресурсы по namespace")
    d.add(timeseries("CPU по namespace (топ-8)", [(f"topk(8, {cpu_ns})", "{{namespace}}")], unit="short", decimals=2, colors=False,
                     description="Сколько ядер процессора использует каждый namespace (топ-8). Данные cAdvisor только с m и n3. "
                                 "Плохо: namespace стабильно ест больше своего запроса.", legend="table", calcs=["mean", "max"]),
          w=12, h=8)
    d.add(timeseries("Память по namespace (топ-8)", [(f"topk(8, {mem_ns})", "{{namespace}}")], unit="bytes", colors=False,
                     description="Рабочий набор памяти (working set) по namespace (топ-8). Плохо: рост без остановки (утечка) "
                                 "или приближение к лимиту ноды.", legend="table", calcs=["mean", "max"]),
          w=12, h=8)

    d.row("Запросы (requests) против фактического использования")
    d.add(timeseries("CPU: запрошено и использовано", [
        (f'sum(kube_pod_container_resource_requests{{resource="cpu",{ksm}}}{cad})', "запрошено (requests)"),
        (f"sum({cpu_ns})", "использовано")], unit="short", decimals=2,
        description="Сумма CPU requests (по нодам с данными cAdvisor) против реального потребления. Если использование сильно ниже "
                    "запроса — резерв зря; если выше — pod'ы живут за счёт соседей (burst)."), w=12, h=8)
    d.add(timeseries("Память: запрошено и использовано", [
        (f'sum(kube_pod_container_resource_requests{{resource="memory",{ksm}}}{cad})', "запрошено (requests)"),
        (f"sum({mem_ns})", "использовано (working set)")], unit="bytes",
        description="Сумма memory requests (по нодам с данными cAdvisor) против working set. Использование выше запроса — "
                    "при нехватке памяти такие pod'ы выселяются первыми."), w=12, h=8)

    d.row("Топ потребителей и состояние")
    ratio = bargauge("Память: факт к запросу по namespace",
                     f'sum by (namespace)(container_memory_working_set_bytes{{container!="",namespace=~"$ns"}}) / '
                     f'sum by (namespace)(label_replace(kube_pod_container_resource_requests{{resource="memory",{ksm}}}, "namespace", "$1", "exported_namespace", "(.*)"))',
                     unit="percentunit", decimals=0, legend="{{namespace}}", mode="gradient",
                     description="Факт ÷ запрос памяти. 100% — используется ровно запрошенное; выше — больше запрошенного "
                                 "(риск вытеснения), много ниже — запрос завышен. Показаны namespace, где запросы заданы.")
    d.add(ratio, w=8, h=8)
    d.add(bargauge("Топ-10 pod'ов по памяти",
                   f'topk(10, sum by (namespace, pod)(container_memory_working_set_bytes{{container!="",pod!="",namespace=~"$ns"}}))',
                   unit="bytes", legend="{{namespace}}/{{pod}}", description="Самые прожорливые по памяти pod'ы (m и n3)."),
          w=8, h=8)
    d.add(bargauge("Топ-10 pod'ов по CPU",
                   f'topk(10, sum by (namespace, pod)(rate(container_cpu_usage_seconds_total{{container!="",pod!="",namespace=~"$ns"}}[$__rate_interval])))',
                   unit="short", decimals=2, legend="{{namespace}}/{{pod}}",
                   description="Самые прожорливые по процессору pod'ы, в ядрах (m и n3)."), w=8, h=8)

    d.row("Рестарты, проблемные pod'ы и тома")
    d.add(timeseries("Рестарты за час по namespace (топ-6)",
                     [(f'topk(6, sum by (exported_namespace)(increase(kube_pod_container_status_restarts_total{{{ksm}}}[1h])))',
                       "{{exported_namespace}}")], unit="none", decimals=0, colors=False, legend="table", calcs=["mean", "max"],
                     description="Перезапуски контейнеров за скользящий час. Фон — операторы CDI/KubeVirt/VM/Grafana "
                                 "(теряют lease при медленном etcd). Плохо: любой pod с 6+ рестартами в час (CrashLoopBackOff)."),
          w=12, h=8)
    phase = timeseries("Pod'ы не в норме", [
        (f'sum(kube_pod_status_phase{{phase="Pending",{ksm}}})', "Pending"),
        (f'sum(kube_pod_status_phase{{phase="Failed",{ksm}}})', "Failed"),
        (f'sum(kube_pod_status_phase{{phase="Unknown",{ksm}}})', "Unknown"),
        (f'count(kube_pod_status_ready{{condition="false",{ksm}}} == 1 and on(uid) kube_pod_status_phase{{phase="Running"}} == 1) or vector(0)',
         "Running, не Ready")], unit="none", decimals=0, colors=False,
        description="Число pod'ов в проблемных состояниях во времени. Ноль — норма; любое устойчивое значение — повод "
                    "смотреть `kubectl describe pod`.")
    phase["fieldConfig"]["overrides"] = status_overrides({"Pending": WARN, "Failed": CRIT, "Unknown": SERIOUS, "Running, не Ready": CAT[0]})
    d.add(phase, w=12, h=8)
    d.add(bargauge("PVC: заполнение, %",
                   '100 * (1 - kubelet_volume_stats_available_bytes{namespace=~"$ns"} / kubelet_volume_stats_capacity_bytes{namespace=~"$ns"})',
                   unit="percent", decimals=0, legend="{{namespace}}/{{persistentvolumeclaim}}", maxv=100,
                   thresholds=steps((85, WARN), (95, CRIT)),
                   description="Заполнение PVC по данным kubelet (m и n3; тома nas kubelet не отдаёт). Плохо: выше 85% (алерт), выше 95% — срочно."),
          w=12, h=7)
    d.add(table("Рестарты за сутки",
                [(f'topk(15, increase(kube_pod_container_status_restarts_total{{{ksm}}}[24h]) > 0)', "")],
                hide=("Time", "__name__", "instance", "job", "uid", "container", "endpoint", "namespace", "pod", "service",
                      "cluster", "prometheus"),
                rename={"exported_namespace": "Namespace", "exported_pod": "Под", "exported_container": "Контейнер",
                        "Value": "Рестартов за 24 ч"}, sort_by="Рестартов за 24 ч", decimals=0,
                description="Контейнеры с рестартами за последние 24 часа (топ-15). Сверху — самые частые; смотрите логи "
                            "`kubectl logs --previous`."), w=12, h=7)
    return d


# ======================================================================= Control plane
def dash_controlplane():
    d = Dash("Control plane", "k8s-controlplane", tags=["cluster", "control-plane"],
             description="etcd, kube-apiserver, scheduler и controller-manager на ноде m (единственный control plane).")
    fsync = lambda q, w="[$__rate_interval]": f"histogram_quantile({q}, sum by (le)(rate(etcd_disk_wal_fsync_duration_seconds_bucket{w})))"  # noqa: E731
    commit = lambda q: f"histogram_quantile({q}, sum by (le)(rate(etcd_disk_backend_commit_duration_seconds_bucket[$__rate_interval])))"  # noqa: E731
    api_p = lambda q, v: f'histogram_quantile({q}, sum by (le)(rate(apiserver_request_duration_seconds_bucket{{verb{v}}}[$__rate_interval])))'  # noqa: E731
    nowatch = '!~"WATCH|CONNECT|LIST"'

    d.row("Сводка")
    d.add(stat("etcd: лидер", "max(etcd_server_has_leader)", unit="none", mappings=up_down_map("ЕСТЬ", "НЕТ"), graph=False,
               instant=True, thresholds=inv_steps((1, GOOD)),
               description="Есть ли у etcd лидер. Без лидера кластер не принимает записи — критично. etcd здесь один (на m)."),
          w=4, h=4)
    d.add(stat("БД etcd к квоте", "max(etcd_mvcc_db_total_size_in_bytes / etcd_server_quota_backend_bytes)", unit="percentunit",
               decimals=1, thresholds=steps((0.6, WARN), (0.85, CRIT)),
               description="Размер файла БД etcd к квоте (2 ГиБ). При достижении квоты etcd переходит в режим «только чтение». "
                           "Сейчас ~3%. Плохо: выше 70% — дефрагментация/чистка."), w=4, h=4)
    d.add(stat("fsync etcd p99", fsync(0.99), unit="s", decimals=2, thresholds=steps((0.1, WARN), (1.5, CRIT)),
               description="99-й перцентиль fsync журнала WAL — главный показатель дисков etcd. Рекомендовано ≤10 мс; на m "
                           "сейчас 0,3–0,9 с (диск тесный, это причина рестартов операторов). Плохо: выше 1,5 с устойчиво (алерт)."),
          w=4, h=4)
    d.add(stat("apiserver p99 (без watch/list)", api_p(0.99, nowatch), unit="s", decimals=1,
               thresholds=steps((1, WARN), (8, CRIT)),
               description="99-й перцентиль задержки запросов к API (кроме WATCH/CONNECT/LIST). Сейчас 2–5 с (слишком много, следствие "
                           "медленного etcd). Плохо: выше 8 с устойчиво (алерт)."), w=4, h=4)
    d.add(stat("apiserver: доля 5xx", 'sum(rate(apiserver_request_total{code=~"5.."}[$__rate_interval])) / sum(rate(apiserver_request_total[$__rate_interval]))',
               unit="percentunit", decimals=2, thresholds=steps((0.02, WARN), (0.05, CRIT)),
               description="Доля ответов 5xx среди всех запросов к apiserver. Норма — до 1% (таймауты при медленном etcd). "
                           "Плохо: выше 5% устойчиво (алерт)."), w=4, h=4)
    d.add(stat("Лидеры scheduler и CM", 'min(leader_election_master_status{name=~"kube-scheduler|kube-controller-manager"})',
               unit="none", mappings=up_down_map("ЕСТЬ", "НЕТ"), graph=False, instant=True, thresholds=inv_steps((1, GOOD)),
               description="Держат ли kube-scheduler и kube-controller-manager lease лидера. НЕТ — планирование и контроллеры не работают "
                           "(обычно после потери lease они перезапускаются сами)."), w=4, h=4)

    d.row("etcd")
    d.add(timeseries("etcd: задержка записи на диск", [
        (fsync(0.99), "fsync WAL p99"), (commit(0.99), "commit БД p99"), (fsync(0.5), "fsync WAL p50")], unit="s", decimals=3,
        description="Время записи на диск: fsync журнала (WAL) и commit файла БД. Норма — единицы миллисекунд, p99 ≤25 мс. "
                    "На m p50 ≈4 мс, но p99 доходит до 1 с — хвост медленных записей роняет lease операторов. Алерт: fsync p99 > 1,5 с 15 минут.",
        threshold_line=True, thresholds=steps((1.5, CRIT))), w=12, h=8)
    d.add(timeseries("etcd: размер БД", [
        ("max(etcd_mvcc_db_total_size_in_bytes)", "файл БД"), ("max(etcd_mvcc_db_total_size_in_use_in_bytes)", "реально занято"),
        ("max(etcd_server_quota_backend_bytes) * 0.7", "порог алерта (70% квоты)")], unit="bytes",
        description="Размер файла БД и доля реально занятого. Если «файл» намного больше «занято» — нужна дефрагментация. "
                    "Порог алерта — 70% квоты (1,4 ГиБ)."), w=12, h=8)
    d.add(timeseries("etcd: запросы и proposals", [
        ("sum(rate(etcd_server_client_requests_total[$__rate_interval]))", "запросы клиентов"),
        ("sum(rate(etcd_server_proposals_committed_total[$__rate_interval]))", "proposals закоммичено"),
        ("sum(rate(etcd_server_proposals_failed_total[$__rate_interval]))", "proposals неудачных"),
        ("max(etcd_server_proposals_pending)", "proposals в очереди")], unit="ops", decimals=1,
        description="Нагрузка на etcd. Неудачные proposals и растущая очередь — etcd не справляется с записью."), w=12, h=8)
    d.add(timeseries("etcd: медленные операции", [
        ("sum(rate(etcd_server_slow_apply_total[$__rate_interval]))", "медленный apply"),
        ("sum(rate(etcd_server_slow_read_indexes_total[$__rate_interval]))", "медленные read index"),
        ("sum(increase(etcd_server_leader_changes_seen_total[$__rate_interval]))", "смены лидера")], unit="ops", decimals=2,
        description="Операции, превысившие порог etcd (100 мс). На m медленные apply идут около 1 в секунду — симптом тесного диска. "
                    "Смены лидера в одиночном etcd быть не должно."), w=12, h=8)

    d.row("kube-apiserver")
    codes = timeseries("apiserver: запросы по кодам", [
        ('sum(rate(apiserver_request_total{code=~"2.."}[$__rate_interval]))', "2xx"),
        ('sum(rate(apiserver_request_total{code=~"3.."}[$__rate_interval]))', "3xx"),
        ('sum(rate(apiserver_request_total{code=~"4.."}[$__rate_interval]))', "4xx"),
        ('sum(rate(apiserver_request_total{code=~"5.."}[$__rate_interval]))', "5xx")], unit="reqps", decimals=2, colors=False,
        description="Запросы к API по классам ответов. 4xx (в основном 404/409) — норма; 5xx — таймауты и ошибки etcd, "
                    "должны быть единичными.")
    codes["fieldConfig"]["overrides"] = status_overrides({"2xx": GOOD, "3xx": NEUTRAL, "4xx": WARN, "5xx": CRIT})
    d.add(codes, w=12, h=8)
    d.add(timeseries("apiserver: задержка запросов", [
        (api_p(0.5, nowatch), "p50"), (api_p(0.99, '=~"GET"'), "p99 чтение (GET)"),
        (api_p(0.99, '=~"POST|PUT|PATCH|DELETE"'), "p99 запись")], unit="s", decimals=2,
        description="Задержка запросов к API (WATCH/LIST исключены). Норма — десятки миллисекунд; на m p99 2–5 с из-за медленного "
                    "etcd. Алерт: общий p99 выше 8 с 15 минут.", threshold_line=True, thresholds=steps((8, CRIT))), w=12, h=8)
    d.add(timeseries("apiserver: запросы в обработке", [
        ('sum(apiserver_current_inflight_requests{request_kind="readOnly"})', "чтение"),
        ('sum(apiserver_current_inflight_requests{request_kind="mutating"})', "изменение"),
        ("sum(apiserver_flowcontrol_current_inqueue_requests)", "в очереди (APF)")], unit="none", decimals=0,
        description="Параллельные запросы. Растущая очередь APF означает, что apiserver не успевает; лимит по умолчанию — 400/200."),
          w=8, h=7)
    d.add(timeseries("apiserver: 5xx по ресурсам (топ-5)",
                     [('topk(5, sum by (resource, code)(rate(apiserver_request_total{code=~"5.."}[$__rate_interval])))', "{{resource}} {{code}}")],
                     unit="reqps", decimals=3, colors=False, legend="table", calcs=["mean", "max"],
                     description="Какие ресурсы чаще всего дают 5xx. Обычно leases/events (таймауты при записи в etcd) и cnpg `clusters`."),
          w=8, h=7)
    d.add(timeseries("apiserver: открытые watch", [
        ('sum(apiserver_longrunning_requests{verb="WATCH"})', "WATCH"),
        ("sum(apiserver_longrunning_requests{verb!=\"WATCH\"})", "прочие долгие")], unit="none", decimals=0,
        description="Открытые долгие запросы. Тысяча WATCH — норма для кластера с операторами; резкий рост — утечка клиентов."),
          w=8, h=7)

    d.row("Планировщик и controller-manager")
    d.add(timeseries("scheduler: очередь pod'ов", [
        ('sum by (queue)(scheduler_pending_pods{queue=~"active|backoff|unschedulable"})', "{{queue}}")], unit="none", decimals=0,
        colors=False, description="Pod'ы в очередях планировщика. unschedulable > 0 долго — pod'у некуда встать (нет ресурсов, taints, "
                                  "nodeSelector); backoff — повторные попытки."), w=8, h=7)
    d.add(timeseries("scheduler: попытки планирования", [
        ("sum by (result)(rate(scheduler_schedule_attempts_total[$__rate_interval]))", "{{result}}")], unit="ops", decimals=3,
        colors=False, description="Попытки назначить pod на ноду по результатам (scheduled / unschedulable / error). "
                                  "Редкая активность — норма: pod'ы создаются нечасто."), w=8, h=7)
    d.add(timeseries("controller-manager: ожидание в очередях (топ-5)", [
        ('topk(5, histogram_quantile(0.99, sum by (name, le)(rate(workqueue_queue_duration_seconds_bucket{job="kube-controller-manager"}[$__rate_interval]))))',
         "{{name}}")], unit="s", decimals=3, colors=False, legend="table", calcs=["mean", "max"],
        description="Сколько задачи ждут в очередях контроллеров (p99). Секунды и больше — контроллеры не успевают за изменениями."),
          w=8, h=7)
    return d


# ======================================================================= Алерты
def alerts():
    A = []
    n = lambda e: nj(e, var=False)  # noqa: E731

    # ---- ноды
    A.append(alert("k8s-node-not-ready", "Нода не Ready",
                   'kube_node_status_condition{condition="Ready",status="true"} == 0', "10m", "critical",
                   "Нода {{ $labels.node }} не Ready уже 10 минут",
                   "Kubernetes считает ноду недоступной (kubelet не отвечает или нода выключена). nas и n3 иногда перезагружаются планово — "
                   "если это не так: `talosctl -n <ip> health` и `kubectl describe node {{ $labels.node }}`. Рабочие нагрузки на ней не работают."))
    A.append(alert("k8s-node-mem-low", "Мало доступной памяти",
                   n("node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes < 0.05"), "15m", "warning",
                   "На ноде {{ $labels.nodename }} доступно меньше 5% памяти",
                   "MemAvailable ниже 5% уже 15 минут (свопа нет). Посмотреть топ потребителей на дашборде «Поды и namespace», "
                   "`kubectl top pod -A --sort-by=memory`; при необходимости уменьшить нагрузку или лимиты. "
                   "На n3 (8 ГБ, GitLab ~4 ГБ) штатно 6–9%, порог 5% стоит чуть ниже (был 10% — алерт висел постоянно, правка 12.11); "
                   "критический порог — 4%. Настоящее лечение для n3 — сервер на 16 ГБ."))
    A.append(alert("k8s-node-mem-critical", "Критически мало памяти",
                   n("node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes < 0.04"), "5m", "critical",
                   "На ноде {{ $labels.nodename }} осталось меньше 4% памяти — скоро OOM",
                   "Доступно меньше 4% памяти: ядро вот-вот начнёт убивать процессы (на m это может быть etcd или apiserver). "
                   "Срочно найти и остановить прожорливый pod: `kubectl top pod -A --sort-by=memory`."))
    A.append(alert("k8s-node-oom-kill", "OOM-kill на ноде",
                   n("increase(node_vmstat_oom_kill[15m]) > 0"), "5m", "warning",
                   "На ноде {{ $labels.nodename }} ядро убило процесс по нехватке памяти (OOM)",
                   "За последние 15 минут было OOM-убийство. Найти жертву: `talosctl -n <ip> dmesg | grep -i oom` и "
                   "`kubectl get pods -A | grep -i oom`; поднять лимиты памяти или убрать виновника. У nas с загрузки уже 34 события — это счётчик, считаем только новые."))
    for sev, thr, pct, fr in (("warning", "0.15", "85", "15m"), ("critical", "0.08", "92", "10m")):
        A.append(alert(f"k8s-disk-{'warn' if sev == 'warning' else 'crit'}", f"Диск заполнен более {pct}%",
                       n(f"node_filesystem_avail_bytes{{{FS_EXCL_ZFS}}} / node_filesystem_size_bytes{{{FS_EXCL_ZFS}}} < {thr}"),
                       fr, sev,
                       "Диск {{ $labels.mountpoint }} на ноде {{ $labels.nodename }} заполнен более чем на " + pct + "%",
                       "Свободно меньше " + str(100 - int(pct)) + "% на разделе ({{ $labels.device }}). Чистить: неиспользуемые образы "
                       "(`talosctl -n <ip> image list`), логи, тома Longhorn на /var/mnt/longhorn. На m раздел /var содержит etcd — не доводить. "
                       "ZFS tank в это правило не входит."))
        A.append(alert(f"k8s-inode-{'warn' if sev == 'warning' else 'crit'}", f"Inode заполнены более {pct}%",
                       n(f"node_filesystem_files_free{{{FS_EXCL_ZFS}}} / node_filesystem_files{{{FS_EXCL_ZFS}}} < {thr} and node_filesystem_files{{{FS_EXCL_ZFS}}} > 0"),
                       fr, sev,
                       "Inode {{ $labels.mountpoint }} на ноде {{ $labels.nodename }} заполнены более чем на " + pct + "%",
                       "Заканчиваются файловые дескрипторы ФС (inode): новые файлы создать не получится при свободном месте. "
                       "Обычно виноваты миллионы мелких файлов (кэш, логи, снимки). Найти каталог и очистить."))
    A.append(alert("k8s-psi-cpu", "Устойчивое давление на процессор",
                   n("rate(node_pressure_cpu_waiting_seconds_total[10m]) > 0.6"), "20m", "warning",
                   "На ноде {{ $labels.nodename }} задачи >60% времени ждут процессор",
                   "PSI CPU выше 60% 20 минут подряд (у m в норме ~20%). Нода перегружена — смотреть топ pod'ов по CPU на дашборде "
                   "«Поды и namespace»; на m — не запускать там лишнего. Это деградация, а не фон."))
    A.append(alert("k8s-psi-memory", "Устойчивое давление на память",
                   n("rate(node_pressure_memory_waiting_seconds_total[10m]) > 0.15"), "15m", "warning",
                   "На ноде {{ $labels.nodename }} задачи >15% времени ждут память",
                   "PSI memory в норме около нуля; значение выше 15% означает постоянный реклейм/рефолты и скорый OOM. "
                   "Проверить топ pod'ов по памяти и MemAvailable, снизить нагрузку."))
    A.append(alert("k8s-psi-io", "Устойчивое давление на диск",
                   n("rate(node_pressure_io_waiting_seconds_total[10m]) > 0.5"), "20m", "warning",
                   "На ноде {{ $labels.nodename }} задачи >50% времени ждут диск",
                   "PSI io выше 50% 20 минут (у m фон 10–30%). Диск насыщен: на m это бьёт по etcd и apiserver, на nas смотреть scrub/resilver ZFS, "
                   "бэкапы и ВМки. Дашборд «Ноды» → «Диски»."))

    # ---- рабочие нагрузки
    A.append(alert("k8s-pod-crashloop", "Pod в CrashLoopBackOff",
                   'kube_pod_container_status_waiting_reason{reason="CrashLoopBackOff"} == 1', "10m", "warning",
                   "Pod {{ $labels.exported_namespace }}/{{ $labels.exported_pod }} в CrashLoopBackOff",
                   "Контейнер {{ $labels.exported_container }} постоянно падает уже 10 минут. `kubectl -n {{ $labels.exported_namespace }} logs "
                   "{{ $labels.exported_pod }} --previous` и `describe pod`."))
    A.append(alert("k8s-pod-restarts", "Частые рестарты контейнера",
                   "increase(kube_pod_container_status_restarts_total[1h]) > 5", "5m", "warning",
                   "Контейнер {{ $labels.exported_namespace }}/{{ $labels.exported_pod }} ({{ $labels.exported_container }}) перезапускается чаще 5 раз в час",
                   "Фон операторов (CDI, KubeVirt, VM, Grafana) — до 4 рестартов в час из-за медленного etcd; больше 5 — уже что-то другое. "
                   "Смотреть логи `--previous` и причину выхода (OOMKilled, Error)."))
    A.append(alert("k8s-pod-not-ready", "Pod не Ready",
                   'kube_pod_status_ready{condition="false"} == 1 and on(uid) kube_pod_status_phase{phase=~"Running|Pending"} == 1',
                   "15m", "warning",
                   "Pod {{ $labels.exported_namespace }}/{{ $labels.exported_pod }} не Ready 15 минут",
                   "Pod запущен/ожидает, но не готов принимать трафик: проба готовности, Pending без ресурсов или образ не тянется. "
                   "`kubectl -n {{ $labels.exported_namespace }} describe pod {{ $labels.exported_pod }}`."))
    A.append(alert("k8s-workload-unavailable", "Deployment/DaemonSet/StatefulSet недоступен",
                   'label_replace(kube_deployment_status_replicas_unavailable > 0, "workload", "deployment/$1", "deployment", "(.*)") or '
                   'label_replace(kube_daemonset_status_number_unavailable > 0, "workload", "daemonset/$1", "daemonset", "(.*)") or '
                   'label_replace(kube_statefulset_replicas - kube_statefulset_status_replicas_ready > 0, "workload", "statefulset/$1", "statefulset", "(.*)")',
                   "15m", "warning",
                   "{{ $labels.exported_namespace }}/{{ $labels.workload }}: есть недоступные реплики 15 минут",
                   "Часть реплик не готова. `kubectl -n {{ $labels.exported_namespace }} get pods` и `rollout status`. "
                   "Если выкатка намеренно зависла (например, на `nas` нет места для нового pod) — довести или откатить."))
    for sev, thr, pct, fr in (("warning", "0.85", "85", "10m"), ("critical", "0.95", "95", "10m")):
        A.append(alert(f"k8s-pvc-{'warn' if sev == 'warning' else 'crit'}", f"PVC заполнен более {pct}%",
                       f"1 - kubelet_volume_stats_available_bytes / kubelet_volume_stats_capacity_bytes > {thr}", fr, sev,
                       "PVC {{ $labels.namespace }}/{{ $labels.persistentvolumeclaim }} заполнен более чем на " + pct + "%",
                       "Том почти полон (по данным kubelet). Расширить PVC (`kubectl patch pvc … spec.resources.requests.storage`; "
                       "Longhorn расширяет онлайн) или почистить данные. Для GitLab/почты/БД это риск остановки сервиса."))
    A.append(alert("k8s-job-failed", "Job завершился с ошибкой",
                   'kube_job_status_failed > 0 unless on(exported_namespace, job_name) (kube_job_complete{condition="true"} == 1)',
                   "5m", "warning",
                   "Job {{ $labels.exported_namespace }}/{{ $labels.job_name }} упал",
                   "Задание исчерпало попытки без успешного завершения. `kubectl -n {{ $labels.exported_namespace }} logs job/{{ $labels.job_name }}`; "
                   "после разбора удалить Job (для CronJob — дождаться следующего запуска)."))

    # ---- control plane
    A.append(alert("k8s-etcd-no-leader", "У etcd нет лидера",
                   "etcd_server_has_leader == 0", "3m", "critical",
                   "etcd на {{ $labels.node }} без лидера",
                   "Без лидера etcd не принимает записи — кластер замер. Срочно: `talosctl -n 2001:db8:2:1::2 service etcd`, "
                   "`talosctl logs etcd`, место на /var и ошибки диска. Перед любыми действиями — `talosctl etcd snapshot`."))
    A.append(alert("k8s-etcd-fsync-slow", "etcd: медленный fsync",
                   "histogram_quantile(0.99, sum by (le)(rate(etcd_disk_wal_fsync_duration_seconds_bucket[15m]))) > 1.5", "15m", "warning",
                   "etcd: fsync p99 выше 1,5 с уже 15 минут",
                   "Диск ноды m не успевает за etcd (базовый фон p99 — 0,3–0,9 с, порог выше обычного). Следствия: таймауты apiserver, рестарты "
                   "операторов, потеря lease. Проверить PSI io и загрузку диска m (дашборд «Ноды»), остановить тяжёлые операции ввода-вывода на m."))
    for sev, thr, pct, fr in (("warning", "0.7", "70", "10m"), ("critical", "0.9", "90", "5m")):
        A.append(alert(f"k8s-etcd-db-{'warn' if sev == 'warning' else 'crit'}", f"БД etcd занимает более {pct}% квоты",
                       f"etcd_mvcc_db_total_size_in_bytes / etcd_server_quota_backend_bytes > {thr}", fr, sev,
                       "БД etcd занимает более " + pct + "% квоты (2 ГиБ)",
                       "При достижении квоты etcd перейдёт в режим только чтения (alarm NOSPACE). Снять снимок `talosctl etcd snapshot`, "
                       "выполнить `talosctl etcd defrag`, найти причину роста (много объектов, события, CRD)."))
    A.append(alert("k8s-apiserver-5xx", "apiserver отвечает ошибками 5xx",
                   'sum(rate(apiserver_request_total{code=~"5.."}[10m])) / sum(rate(apiserver_request_total[10m])) > 0.05', "10m", "warning",
                   "Более 5% запросов к apiserver заканчиваются 5xx",
                   "Обычно это таймауты из-за etcd (фон — до 1%). Смотреть дашборд «Control plane»: fsync etcd, ресурсы с 5xx. "
                   "`kubectl get --raw /readyz?verbose` и логи kube-apiserver на m."))
    A.append(alert("k8s-apiserver-latency", "apiserver отвечает слишком медленно",
                   'histogram_quantile(0.99, sum by (le)(rate(apiserver_request_duration_seconds_bucket{verb!~"WATCH|CONNECT|LIST"}[15m]))) > 8',
                   "15m", "warning",
                   "apiserver: p99 задержки запросов выше 8 с уже 15 минут",
                   "Базовый фон на m — 2–5 с (медленный etcd), порог выбран выше. Выше 8 с — деградация: проверить etcd fsync, PSI CPU/IO на m, "
                   "не запущено ли тяжёлое (массовый LIST, бэкап) на ноде m."))
    return A


def main():
    docs = [dash_nodes().manifest(NS, FOLDER), dash_pods().manifest(NS, FOLDER), dash_controlplane().manifest(NS, FOLDER)]
    write_yaml(os.path.join(HERE, "dashboards.yaml"), docs, header=HEADER)
    rules = alerts()
    nodes = [r for r in rules if r["uid"].startswith(("k8s-node", "k8s-disk", "k8s-inode", "k8s-psi"))]
    work = [r for r in rules if r["uid"].startswith(("k8s-pod", "k8s-workload", "k8s-pvc", "k8s-job"))]
    cp = [r for r in rules if r["uid"].startswith(("k8s-etcd", "k8s-apiserver"))]
    assert len(nodes) + len(work) + len(cp) == len(rules)
    groups = [rule_group_manifest("k8s-nodes", NS, FOLDER, nodes), rule_group_manifest("k8s-workloads", NS, FOLDER, work),
              rule_group_manifest("k8s-controlplane", NS, FOLDER, cp)]
    write_yaml(os.path.join(HERE, "alerts.yaml"), groups, header=HEADER)


if __name__ == "__main__":
    main()
