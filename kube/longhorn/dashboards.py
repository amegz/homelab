#!/usr/bin/env python3
"""Генератор дашборда и алертов Grafana для Longhorn (m и n3; по одной реплике на том, strict-local).

Запуск: python3 -I kube/longhorn/dashboards.py  -> пишет dashboards.yaml и alerts.yaml рядом.
Метрики: job=longhorn-backend (longhorn-manager, порт 9500) и kubelet_volume_stats_* для заполнения ФС томов.
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../../apps/monitoring/dashgen"))
from dash import *  # noqa: E402,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "longhorn-system", "f-storage"
NOISE = ("Time", "__name__", "cluster", "container", "endpoint", "instance", "job", "namespace", "pod",
         "prometheus", "service", "volume")


def col(name, unit=None, thresholds=None, decimals=None, mappings=None):
    props = []
    if unit:
        props.append({"id": "unit", "value": unit})
    if decimals is not None:
        props.append({"id": "decimals", "value": decimals})
    if thresholds:
        props += [{"id": "thresholds", "value": thresholds}, {"id": "color", "value": {"mode": "thresholds"}},
                  {"id": "custom.cellOptions", "value": {"type": "color-background", "mode": "basic"}}]
    if mappings:
        props.append({"id": "mappings", "value": mappings})
    return {"matcher": {"id": "byName", "options": name}, "properties": props}


node = var_query("node", "Узел", "label_values(longhorn_node_status, node)")
pvc = var_query("pvc", "Том (PVC)", "label_values(longhorn_volume_robustness, pvc)")
d = Dash("Longhorn", "longhorn-overview", tags=["storage", "longhorn"], variables=[node, pvc],
         description="Блочное хранилище Longhorn на m и n3: здоровье томов и узлов, ёмкость дисков, реплики, нагрузка. "
                     "Источник: longhorn-manager (job longhorn-backend). Тома с одной репликой на ноде пода (strict-local).")

N, V = 'node=~"$node"', 'pvc=~"$pvc"'

d.row("Сводка")
d.add(stat("Узлы Longhorn", 'min(longhorn_node_status{condition="ready"})', unit="none", graph=False, color_mode="background",
           mappings=up_down_map("ВСЕ ГОТОВЫ", "ЕСТЬ НЕ ГОТОВЫЕ"), text_size=24,
           description="Готовность узлов (condition ready): если хотя бы один узел не готов — тома на нём недоступны. "
                       "Плановые перезагрузки nas/n3 могут давать кратковременный сбой."), w=4, h=4)
d.add(stat("Диски Longhorn", 'min(longhorn_disk_status{condition="ready"})', unit="none", graph=False, color_mode="background",
           mappings=up_down_map("ВСЕ ГОТОВЫ", "ЕСТЬ НЕ ГОТОВЫЕ"), text_size=24,
           description="Готовность дисков Longhorn (/var/mnt/longhorn на узлах). Неготовый диск не принимает реплики."), w=4, h=4)
d.add(stat("Здоровые тома", 'sum(longhorn_volume_robustness{state="healthy"})', unit="none", decimals=0, graph=False,
           color={"mode": "fixed", "fixedColor": GOOD},
           description="Число томов в состоянии healthy (все реплики работают). Должно совпадать с числом томов."), w=4, h=4)
d.add(stat("Тома с проблемой", 'sum(longhorn_volume_robustness{state=~"degraded|faulted"})', unit="none", decimals=0,
           thresholds=steps((1, CRIT)), color_mode="background", graph=False,
           description="Тома degraded (потеряна реплика) или faulted (данные недоступны). Ноль — норма; при одной реплике "
                       "на том degraded означает, что реплика пересоздаётся."), w=4, h=4)
d.add(stat("Диск: занято, макс.", "100 * max(longhorn_node_storage_usage_bytes / longhorn_node_storage_capacity_bytes)",
           unit="percent", decimals=0, thresholds=steps((80, WARN), (90, CRIT)),
           description="Самый заполненный диск Longhorn (занято всеми, включая не-Longhorn данные раздела). "
                       "Алерты: warning при свободном < 20%, critical при < 10%."), w=4, h=4)
d.add(stat("Запланировано, макс.",
           "100 * max(longhorn_node_storage_scheduled_bytes / (longhorn_node_storage_capacity_bytes - longhorn_node_storage_reservation_bytes))",
           unit="percent", decimals=0, thresholds=steps((80, WARN), (90, SERIOUS), (97, CRIT)),
           description="Сколько места на узле уже «обещано» размерами томов относительно доступного Longhorn (ёмкость минус резерв). "
                       "Ближе к 100% — новый том на этот узел не запланируется, даже если физически место есть."), w=4, h=4)

d.row("Тома и реплики")
d.add(state_timeline("Состояние томов", [('longhorn_volume_robustness{state="healthy",%s}' % V, "{{pvc}}")],
                     mappings=up_down_map("healthy", "ПРОБЛЕМА"),
                     description="Здоровье каждого тома во времени. Красная полоса — том degraded/faulted/unknown "
                                 "(unknown бывает у отсоединённого тома)."), w=8, h=7)
d.add(timeseries("Реплики по режимам",
                 [('count(longhorn_engine_replica_mode{mode="RW"} == 1) or vector(0)', "RW — работают"),
                  ('count(longhorn_engine_replica_mode{mode="WO"} == 1) or vector(0)', "WO — идёт ребилд"),
                  ('count(longhorn_engine_replica_mode{mode="ERR"} == 1) or vector(0)', "ERR — ошибка")],
                 unit="none", decimals=0, minv=0, fill=10,
                 description="Реплики по режимам движка: RW — нормально, WO — перестраивается (ребилд), ERR — отказавшая. "
                             "WO дольше часа и любые ERR — повод смотреть Longhorn UI (longhorn.example.com)."), w=8, h=7)
d.add(bargauge("Заполнение ФС томов",
               ('max by (persistentvolumeclaim)(kubelet_volume_stats_used_bytes) / max by (persistentvolumeclaim)(kubelet_volume_stats_capacity_bytes)'
                ' and on (persistentvolumeclaim) label_replace(max by (pvc)(longhorn_volume_capacity_bytes{%s}), "persistentvolumeclaim", "$1", "pvc", "(.*)")' % V),
               unit="percentunit", legend="{{persistentvolumeclaim}}", minv=0, maxv=1, decimals=0,
               thresholds=steps((0.7, WARN), (0.9, CRIT)),
               description="Занятость файловой системы внутри тома (по данным kubelet). Выше 90% — расширить PVC "
                           "(Longhorn умеет online-расширение) или почистить данные."), w=8, h=7)

d.row("Ёмкость дисков")
d.add(bargauge("Занято на диске узла",
               "100 * longhorn_node_storage_usage_bytes{%s} / longhorn_node_storage_capacity_bytes{%s}" % (N, N),
               unit="percent", legend="{{node}}", minv=0, maxv=100, decimals=0, thresholds=steps((80, WARN), (90, CRIT)),
               description="Доля занятого места на диске Longhorn узла (раздел /var/mnt/longhorn). Свыше 80% — warning, "
                           "свыше 90% — critical; Longhorn при нехватке места перестаёт создавать реплики."), w=8, h=8)
d.add(timeseries("Диск: занято, запланировано, доступно",
                 [("longhorn_node_storage_usage_bytes{%s}" % N, "{{node}}: занято"),
                  ("longhorn_node_storage_scheduled_bytes{%s}" % N, "{{node}}: запланировано томами"),
                  ("longhorn_node_storage_capacity_bytes{%s} - longhorn_node_storage_reservation_bytes{%s}" % (N, N),
                   "{{node}}: доступно для томов")],
                 unit="bytes", minv=0, colors=False, legend="table", fill=6,
                 description="Три уровня на каждом узле: фактически занято, запланировано размерами томов (тонкое выделение) "
                             "и предел, доступный Longhorn (ёмкость минус резерв). Запланированное не должно упираться в предел."),
      w=16, h=8)

d.row("Нагрузка томов")
d.add(timeseries("IOPS",
                 [("sum by (pvc)(longhorn_volume_read_iops{%s}) + sum by (pvc)(longhorn_volume_write_iops{%s})" % (V, V), "{{pvc}}")],
                 unit="iops", decimals=0, minv=0, stack=True, colors=False, legend="table", calcs=["mean", "max"],
                 description="Операции чтения + записи в секунду по томам. Основной потребитель — база PostgreSQL почты и GitLab; "
                             "постоянно высокий IOPS без причины — повод посмотреть приложение."), w=8, h=8)
d.add(timeseries("Пропускная способность",
                 [("sum(longhorn_volume_read_throughput{%s})" % V, "Чтение"), ("sum(longhorn_volume_write_throughput{%s})" % V, "Запись")],
                 unit="Bps", minv=0,
                 description="Суммарная скорость чтения и записи выбранных томов. Всплески записи — резервные копии, обновления, импорт."),
      w=8, h=8)
d.add(timeseries("Латентность",
                 [("max(longhorn_volume_read_latency{%s})" % V, "Чтение (макс. по томам)"),
                  ("max(longhorn_volume_write_latency{%s})" % V, "Запись (макс. по томам)")],
                 unit="ns", minv=0,
                 description="Задержка операций тома (Longhorn отдаёт наносекунды). Для NVMe на той же ноде обычно единицы миллисекунд; "
                             "десятки мс на запись — диск перегружен. Нулевая задержка при нулевой нагрузке — норма."),
      w=8, h=8)

d.row("Ресурсы Longhorn")
d.add(timeseries("CPU компонентов",
                 [("longhorn_instance_manager_cpu_usage_millicpu{%s}" % N, "{{node}}: instance-manager"),
                  ("longhorn_manager_cpu_usage_millicpu{%s}" % N, "{{node}}: manager")],
                 unit="suffix: мCPU", decimals=0, minv=0, colors=False, legend="table",
                 description="Потребление CPU instance-manager (движки/реплики) и longhorn-manager в милли-ядрах. "
                             "На узле m ресурсов мало: рост instance-manager значит рост нагрузки на диск."), w=12, h=7)
d.add(timeseries("Память компонентов",
                 [("longhorn_instance_manager_memory_usage_bytes{%s}" % N, "{{node}}: instance-manager"),
                  ("longhorn_manager_memory_usage_bytes{%s}" % N, "{{node}}: manager")],
                 unit="bytes", minv=0, colors=False, legend="table",
                 description="Память instance-manager и longhorn-manager. Растущая без остановки — утечка или лишние снимки."),
      w=12, h=7)

d.row("Тома подробно")
BY = "max by (volume, pvc, node)"
LBL = "(max by (volume, pvc, node)(longhorn_volume_capacity_bytes{%s,%s}) * 0 + 1)" % (V, N)
TQ = [
    (f"{BY}(longhorn_volume_robustness{{state=\"healthy\",{V},{N}}})", ""),
    (f"{BY}(longhorn_volume_capacity_bytes{{{V},{N}}})", ""),
    (f"{BY}(longhorn_volume_actual_size_bytes{{{V},{N}}})", ""),
    (f"count by (volume)(longhorn_replica_info) * on(volume) group_left(pvc, node) {LBL}", ""),
    (f"{BY}(longhorn_volume_read_iops{{{V},{N}}})", ""),
    (f"{BY}(longhorn_volume_write_iops{{{V},{N}}})", ""),
]
t = table("Тома", TQ, hide=NOISE, sort_by="Том", desc=False,
          rename={"pvc": "Том", "node": "Узел", "Value #A": "Здоровье", "Value #B": "Размер", "Value #C": "На диске",
                  "Value #D": "Реплик", "Value #E": "IOPS чтение", "Value #F": "IOPS запись"},
          overrides=[col("Здоровье", thresholds=inv_steps((1, GOOD)), mappings=[{"type": "value", "options": {
                          "1": {"text": "healthy", "color": GOOD, "index": 0},
                          "0": {"text": "ПРОБЛЕМА", "color": CRIT, "index": 1}}}]),
                     col("Размер", "bytes", decimals=1), col("На диске", "bytes", decimals=1),
                     col("Реплик", "none", decimals=0), col("IOPS чтение", "iops", decimals=0),
                     col("IOPS запись", "iops", decimals=0)],
          description="Каждый том: узел, здоровье, номинальный размер, фактически занято на диске (тонкое выделение, со снимками), "
                      "число реплик (по замыслу 1, strict-local) и текущие IOPS.")
t["transformations"][-1]["options"]["indexByName"] = {n: i for i, n in enumerate(
    ["pvc", "node", "Value #A", "Value #B", "Value #C", "Value #D", "Value #E", "Value #F"])}
d.add(t, w=24, h=8)

# ====================================================================== алерты
rules = [
    alert("longhorn-volume-degraded", "Longhorn: том degraded", 'longhorn_volume_robustness{state="degraded"} == 1', "30m",
          "warning", "Longhorn: том {{ $labels.pvc }} ({{ $labels.pvc_namespace }}) degraded уже 30 минут",
          "У тома потеряна реплика (при одной реплике на том — ребилд/пересоздание затянулось). Что делать: Longhorn UI "
          "(longhorn.example.com) -> Volume -> состояние реплик; `kubectl -n longhorn-system get replicas.longhorn.io`; "
          "проверить диск и место на узле {{ $labels.node }}."),
    alert("longhorn-volume-faulted", "Longhorn: том faulted", 'longhorn_volume_robustness{state="faulted"} == 1', "5m",
          "critical", "Longhorn: том {{ $labels.pvc }} ({{ $labels.pvc_namespace }}) faulted — данные недоступны",
          "Все реплики тома потеряны или недоступны, приложение остаётся без диска. Что делать срочно: Longhorn UI -> Volume "
          "-> Salvage (если реплика цела на диске), проверить узел {{ $labels.node }} и диск; для почты и GitLab это простой сервиса."),
    alert("longhorn-node-not-ready", "Longhorn: узел не готов", 'longhorn_node_status{condition="ready"} == 0', "10m", "warning",
          "Longhorn: узел {{ $labels.node }} не готов",
          "Узел Longhorn не готов дольше 10 минут (не плановая перезагрузка?). Тома на нём недоступны. Что делать: "
          "`kubectl get nodes`, `kubectl -n longhorn-system get pods -o wide`, логи longhorn-manager на узле."),
    alert("longhorn-disk-not-ready", "Longhorn: диск не готов", 'longhorn_disk_status{condition="ready"} == 0', "15m", "critical",
          "Longhorn: диск {{ $labels.disk }} на узле {{ $labels.node }} не готов",
          "Диск Longhorn недоступен (нет раздела /var/mnt/longhorn, ошибка ФС или нет места). Реплики на нём не работают. "
          "Что делать: Longhorn UI -> Node -> диск, `talosctl -n <узел> ls /var/mnt/longhorn`, dmesg ноды."),
    alert("longhorn-disk-free-low", "Longhorn: мало места на диске",
          '1 - longhorn_node_storage_usage_bytes / longhorn_node_storage_capacity_bytes < 0.20 and '
          '1 - longhorn_node_storage_usage_bytes / longhorn_node_storage_capacity_bytes >= 0.10', "15m", "warning",
          "Longhorn: на узле {{ $labels.node }} свободно меньше 20% диска",
          "Свободного места на диске Longhorn меньше 20%. Что делать: найти крупные тома/снимки (Longhorn UI), удалить старые "
          "снимки, расширить PVC осознанно; в крайнем случае увеличить раздел longhorn на узле."),
    alert("longhorn-disk-free-crit", "Longhorn: места почти нет",
          '1 - longhorn_node_storage_usage_bytes / longhorn_node_storage_capacity_bytes < 0.10', "10m", "critical",
          "Longhorn: на узле {{ $labels.node }} свободно меньше 10% диска",
          "Диск Longhorn почти заполнен: Longhorn перестаёт создавать реплики и снимки, тома могут уйти в ошибку записи. "
          "Что делать срочно: освободить место (снимки, ненужные тома, логи GitLab), затем расширять раздел."),
    alert("longhorn-rebuild-stuck", "Longhorn: ребилд затянулся", 'longhorn_engine_replica_mode{mode="WO"} == 1', "1h", "warning",
          "Longhorn: реплика {{ $labels.replica }} тома {{ $labels.volume }} перестраивается больше часа",
          "Реплика в режиме WriteOnly (ребилд) дольше часа — обычно минуты. Что делать: Longhorn UI -> Volume, "
          "`kubectl -n longhorn-system get engines.longhorn.io,replicas.longhorn.io`, сеть/диск узла."),
    alert("longhorn-replica-error", "Longhorn: реплика в ошибке",
          'longhorn_engine_replica_mode{mode="ERR"} == 1 or longhorn_replica_state{state="error"} == 1', "5m", "critical",
          "Longhorn: реплика {{ $labels.replica }} тома {{ $labels.volume }} в состоянии ошибки",
          "Реплика отказала (режим ERR или состояние error). При одной реплике на том это прямая угроза данным. Что делать: "
          "Longhorn UI -> Volume -> реплики, логи instance-manager на узле; проверить диск (SMART/ФС) и свободное место."),
    alert("longhorn-metrics-missing", "Longhorn: нет метрик менеджера",
          'up{job="longhorn-backend"} == 0 or absent(up{job="longhorn-backend"} == 1)', "10m", "warning",
          "Longhorn: longhorn-manager не отдаёт метрики ({{ $labels.instance }})",
          "Не собираются метрики longhorn-manager: алерты по томам слепы. Что делать: "
          "`kubectl -n longhorn-system get pods -l app=longhorn-manager -o wide`, CiliumNetworkPolicy longhorn-manager-metrics."),
]

hdr = ("Дашборд «Longhorn» (longhorn-overview), папка Grafana f-storage.\n"
       "Сгенерировано kube/longhorn/dashboards.py — НЕ ПРАВИТЬ РУКАМИ, править генератор и запускать: "
       "python3 -I kube/longhorn/dashboards.py\n"
       "Применяет apps/monitoring/dashboards.sh.")
write_yaml(os.path.join(HERE, "dashboards.yaml"), [d.manifest(NS, FOLDER)], header=hdr)
write_yaml(os.path.join(HERE, "alerts.yaml"), [rule_group_manifest("longhorn-alerts", NS, FOLDER, rules)],
           header=hdr.replace("Дашборд «Longhorn» (longhorn-overview), папка Grafana f-storage.",
                              "Алерты Longhorn, папка Grafana f-storage."))
