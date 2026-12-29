"""Генератор дашборда и алертов Grafana для Syncthing (метрики /metrics самого Syncthing 2.x).

Запуск: python3 -I apps/syncthing/dashboards.py  -> dashboards.yaml, alerts.yaml рядом со скриптом.
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../monitoring/dashgen"))
from dash import *  # noqa: E402,F401,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "syncthing", "f-home"
J = 'job="syncthing/syncthing"'
S = "syncthing_model_folder_summary"

# Метки папки/устройства: метрики несут только id (folder, device), человекочитаемые label/name берём из *_config_*_info (значение всегда 1)
FJ = 'on(folder) group_left(label) syncthing_config_folder_info{label=~"$folder"}'
DJ = 'on(device) group_left(name) syncthing_config_device_info{name=~"$device"}'

HEADER = """Дашборд и алерты Syncthing (папка Grafana f-home). СГЕНЕРИРОВАНО apps/syncthing/dashboards.py — руками не править.
Применяет apps/monitoring/dashboards.sh. Метрики: /metrics Syncthing (job syncthing/syncthing) и kube-state-metrics для лимита памяти."""

d = Dash("Syncthing", "sync-overview", tags=["home", "syncthing"],
         variables=[var_query("folder", "Папка", "label_values(syncthing_config_folder_info, label)"),
                    var_query("device", "Устройство", "label_values(syncthing_config_device_info, name)")],
         description="Syncthing на nas: папки, устройства, трафик, очередь синхронизации и ресурсы.")

# Состояния папки (syncthing_model_folder_state): 0 покой, 1 сканирует, 2 ждёт скана, 3 ждёт синхронизации, 4 готовится,
# 5 синхронизирует, 6 очищает, 7 ждёт очистки, 8 ошибка
ST = {0: ("простаивает", GOOD), 1: ("сканирует", CAT[0]), 2: ("ждёт скана", WARN), 3: ("ждёт синхронизации", WARN),
      4: ("готовится", CAT[0]), 5: ("синхронизирует", CAT[0]), 6: ("очищает", CAT[0]), 7: ("ждёт очистки", WARN),
      8: ("ОШИБКА", CRIT)}
folder_map = [{"type": "value", "options": {str(k): {"text": v[0], "color": v[1], "index": k} for k, v in ST.items()}}]
online_map = [{"type": "value", "options": {"0": {"text": "офлайн", "color": NEUTRAL, "index": 0},
                                            "1": {"text": "онлайн", "color": GOOD, "index": 1}}}]

# ------------------------------------------------------------------ Сводка
d.row("Сводка")
d.add(stat("Syncthing", f"up{{{J}}}", unit="none", thresholds=steps((1, GOOD), base=CRIT), mappings=up_down_map(),
           color_mode="background", graph=False,
           description="Отдаёт ли Syncthing метрики. DOWN — под лежит или /metrics недоступен."), w=4, h=4)
d.add(stat("Устройств онлайн", "count(syncthing_connections_active > 0) or vector(0)", unit="none", decimals=0,
           description="Сколько устройств сейчас подключено к nas. Телефоны и ноутбуки уходят и приходят — сам по себе спад не проблема; "
                       "постоянные устройства должны быть на связи."), w=4, h=4)
d.add(stat("Данных в папках", f'sum({S}{{{J},scope="global",type="bytes"}})', unit="bytes", decimals=1,
           description="Общий объём файлов во всех синхронизируемых папках (глобальное состояние кластера Syncthing)."), w=4, h=4)
d.add(stat("Осталось докачать", f'sum({S}{{{J},scope="need",type="bytes"}})', unit="bytes", decimals=1,
           thresholds=steps((1, CAT[0]), (10 * 2**30, WARN), (200 * 2**30, SERIOUS)),
           description="Сколько байт nas ещё должен получить от других устройств. 0 — всё синхронно. Небольшое значение — штатная синхронизация; "
                       "большое и не убывающее — смотреть на связь устройств и ошибки папок."), w=4, h=4)
d.add(stat("Ошибки папок", f"(count(syncthing_model_folder_state{{{J}}} >= 8) > bool 0) or vector(0)", unit="none",
           thresholds=steps((1, CRIT)), mappings=ok_problem_map(), color_mode="background", graph=False,
           description="ПРОБЛЕМА — хотя бы одна папка в состоянии «ошибка» (нет доступа к каталогу, нет места, сломана метка .stfolder)."),
      w=4, h=4)
d.add(stat("Конфликтов за 24 ч", f"sum(increase(syncthing_model_folder_conflicts_total{{{J}}}[1d]))", unit="none", decimals=0,
           thresholds=steps((1, WARN)), graph=False,
           description="Новые конфликтные копии файлов (*.sync-conflict-*) за сутки: один и тот же файл правили на двух устройствах одновременно. "
                       "Накопительный счётчик по папке example большой — это история, смотреть нужно на прирост."),
      w=4, h=4)

# ------------------------------------------------------------------ Состояние
d.row("Состояние")
d.add(state_timeline("Папки", [(f"syncthing_model_folder_state * {FJ}", "{{label}}")], mappings=folder_map,
                     description="Что делает каждая папка: простаивает (зелёный), сканирует/синхронизирует (синий), ждёт очереди (жёлтый), ОШИБКА (красный). "
                                 "Долгая «ошибка» — разбираться в логах пода."), w=12, h=8)
d.add(state_timeline("Устройства", [(f"(syncthing_connections_active > bool 0) * {DJ}", "{{name}}")], mappings=online_map,
                     description="Подключено ли устройство к nas. Серое «офлайн» — штатно для телефонов и ноутбуков; "
                                 "постоянные устройства офлайн больше нескольких часов — повод проверить. Сам nas в списке не показан."),
      w=12, h=8)

# ------------------------------------------------------------------ Трафик
d.row("Трафик")
d.add(timeseries("Скорость обмена",
                 [(f"sum(rate(syncthing_protocol_recv_bytes_total{{{J}}}[$__rate_interval]) * {DJ})", "приём"),
                  (f"sum(rate(syncthing_protocol_sent_bytes_total{{{J}}}[$__rate_interval]) * {DJ})", "отдача")],
                 unit="Bps", decimals=1, minv=0,
                 description="Суммарный трафик протокола Syncthing с выбранными устройствами: приём — nas получает, отдача — nas раздаёт. "
                             "Без служебного трафика GUI и других сервисов."), w=8, h=8)
d.add(timeseries("Приём по устройствам", [(f"rate(syncthing_protocol_recv_bytes_total{{{J}}}[$__rate_interval]) * {DJ}", "{{name}}")],
                 unit="Bps", decimals=1, minv=0, colors=False, legend="table", calcs=["mean", "max"],
                 description="Кто присылает данные на nas (средняя и максимальная скорость за период)."), w=8, h=8)
d.add(timeseries("Отдача по устройствам", [(f"rate(syncthing_protocol_sent_bytes_total{{{J}}}[$__rate_interval]) * {DJ}", "{{name}}")],
                 unit="Bps", decimals=1, minv=0, colors=False, legend="table", calcs=["mean", "max"],
                 description="Кому nas отдаёт данные (средняя и максимальная скорость за период)."), w=8, h=8)

# ------------------------------------------------------------------ Синхронизация
d.row("Синхронизация")
d.add(timeseries("Осталось докачать по папкам",
                 [(f'sum by(label)({S}{{{J},scope="need",type="bytes"}} * {FJ})', "{{label}}")],
                 unit="bytes", decimals=1, minv=0, colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Очередь на получение по папкам. Ступенька вверх — на другом устройстве появились файлы, спад — nas их докачивает. "
                             "Плоская ненулевая линия много часов — синхронизация застряла (алерт sync-stuck)."), w=8, h=8)
d.add(timeseries("Скорость хеширования",
                 [(f"sum by(label)(rate(syncthing_scanner_hashed_bytes_total{{{J}}}[$__rate_interval]) * {FJ})", "{{label}}")],
                 unit="Bps", decimals=1, minv=0, colors=False, legend="table", calcs=["mean", "max"],
                 description="Скорость, с которой Syncthing читает и хеширует файлы при сканировании и приёме. Высокая и долгая — нагрузка на диск tank."),
      w=8, h=8)
d.add(timeseries("Подключения и отключения",
                 [(f'sum(increase(syncthing_events_total{{{J},event="DeviceConnected",state="created"}}[$__rate_interval]))', "подключений"),
                  (f'sum(increase(syncthing_events_total{{{J},event="DeviceDisconnected",state="created"}}[$__rate_interval]))', "отключений")],
                 unit="none", decimals=0, minv=0,
                 description="События подключения/отключения устройств. Частые обрывы подряд — нестабильная сеть у клиента или NAT."), w=8, h=8)

# ------------------------------------------------------------------ Ресурсы
d.row("Ресурсы")
d.add(timeseries("CPU Syncthing", [(f"rate(process_cpu_seconds_total{{{J}}}[$__rate_interval])", "CPU (ядер)")],
                 unit="short", decimals=2, minv=0,
                 description="Использование процессором процесса Syncthing в ядрах (1 = одно ядро). Запрос пода — 0,2 ядра; "
                             "кратковременные пики при сканировании нормальны. cAdvisor для nas не собирается, поэтому метрика самого процесса."),
      w=8, h=8)
d.add(timeseries("Память Syncthing",
                 [(f"process_resident_memory_bytes{{{J}}}", "RSS процесса"),
                  ('max(kube_pod_container_resource_limits{exported_namespace="syncthing",exported_container="syncthing",resource="memory"})', "лимит пода")],
                 unit="bytes", decimals=1, minv=0,
                 description="Резидентная память процесса против лимита пода (4 ГиБ). Приближение к лимиту — OOM-рестарт; база большая (260 тыс. файлов), рост при сканировании нормален."),
      w=8, h=8)
d.add(timeseries("Дескрипторы и горутины",
                 [(f"process_open_fds{{{J}}}", "открытых файлов"), (f"go_goroutines{{{J}}}", "горутин")],
                 unit="short", decimals=0, minv=0,
                 description="Открытые файловые дескрипторы и горутины Go. Монотонный рост без спада — утечка; лимит дескрипторов огромный (1048576)."),
      w=8, h=8)

# ------------------------------------------------------------------ Папки (таблица)
d.row("Папки")


def per_folder(expr):
    return f"max by(folder)({expr} * {FJ.replace('group_left(label)', 'group_left()')})"


t = table("Состояние папок", [
    (f"max by(folder, label, path, type, paused)(syncthing_config_folder_info{{label=~\"$folder\"}})", ""),
    (per_folder(f'{S}{{{J},scope="global",type="files"}}'), ""),
    (per_folder(f'{S}{{{J},scope="global",type="bytes"}}'), ""),
    (per_folder(f'{S}{{{J},scope="need",type="files"}}'), ""),
    (per_folder(f'{S}{{{J},scope="need",type="bytes"}}'), ""),
    (per_folder(f'syncthing_model_folder_conflicts_total{{{J}}}'), ""),
    (per_folder(f'syncthing_model_folder_state{{{J}}}'), ""),
], description="Все папки Syncthing: путь на tank, тип, число файлов и размер, очередь докачки и накопленные конфликты. "
               "«Нужно» больше 0 — папка ещё не синхронна. Конфликты — счётчик с запуска, а не за период.",
    unit="short", hide=("__name__",))
t["transformations"] = [
    {"id": "joinByField", "options": {"byField": "folder", "mode": "outer"}},
    {"id": "organize", "options": {
        "excludeByName": {"Time": True, "Time 1": True, "Time 2": True, "Time 3": True, "Time 4": True, "Time 5": True,
                          "Time 6": True, "Time 7": True, "folder": True, "Value #A": True},
        "indexByName": {"label": 0, "path": 1, "type": 2, "paused": 3, "Value #G": 4, "Value #B": 5, "Value #C": 6,
                        "Value #D": 7, "Value #E": 8, "Value #F": 9},
        "renameByName": {"label": "Папка", "path": "Путь", "type": "Тип", "paused": "На паузе", "Value #G": "Состояние",
                         "Value #B": "Файлов", "Value #C": "Размер", "Value #D": "Нужно файлов", "Value #E": "Нужно байт",
                         "Value #F": "Конфликтов"}}}]
t["fieldConfig"]["overrides"] = [
    {"matcher": {"id": "byName", "options": n}, "properties": props}
    for n, props in [
        ("Файлов", [{"id": "unit", "value": "short"}, {"id": "decimals", "value": 0}]),
        ("Размер", [{"id": "unit", "value": "bytes"}, {"id": "decimals", "value": 1}]),
        ("Нужно файлов", [{"id": "unit", "value": "short"}, {"id": "decimals", "value": 0}]),
        ("Нужно байт", [{"id": "unit", "value": "bytes"}, {"id": "decimals", "value": 1},
                        {"id": "color", "value": {"mode": "thresholds"}},
                        {"id": "thresholds", "value": steps((1, WARN))}, {"id": "custom.cellOptions", "value": {"type": "color-text"}}]),
        ("Конфликтов", [{"id": "unit", "value": "short"}, {"id": "decimals", "value": 0}]),
        ("Состояние", [{"id": "unit", "value": "none"}, {"id": "mappings", "value": folder_map},
                       {"id": "custom.cellOptions", "value": {"type": "color-text"}}]),
    ]]
d.add(t, w=24, h=9)

out = [d.manifest(NS, FOLDER)]
write_yaml(os.path.join(HERE, "dashboards.yaml"), out, header=HEADER)

# ------------------------------------------------------------------ Алерты
FJ_ALERT = FJ.replace('{label=~"$folder"}', "")
DJ_ALERT = DJ.replace('{name=~"$device"}', "")
rules = [
    alert("sync-metrics-down", "Syncthing: нет метрик",
          f'absent(up{{{J}}}) or up{{{J}}} == 0', for_="10m", severity="warning",
          summary="Syncthing: сервис не отдаёт метрики больше 10 минут",
          description="Под syncthing на nas недоступен или /metrics не отвечает: синхронизация не идёт. "
                      "Проверить: kubectl -n syncthing get pods; kubectl -n syncthing logs deploy/syncthing. Частая причина — перезагрузка nas."),
    alert("sync-folder-error", "Syncthing: ошибка папки",
          f"syncthing_model_folder_state{{{J}}} >= 8 or syncthing_model_folder_state{{{J}}} < 0", for_="10m", severity="warning",
          summary="Syncthing: папка {{ $labels.folder }} в состоянии ошибки больше 10 минут",
          description="Папка не синхронизируется. Открыть https://sync.example.com, посмотреть текст ошибки у папки "
                      "(обычно нет каталога/метки .stfolder, нет прав или места). Логи: kubectl -n syncthing logs deploy/syncthing. "
                      "Идентификатор в метке folder, имя — в таблице «Состояние папок» на дашборде."),
    alert("sync-stuck", "Syncthing: синхронизация застряла",
          f'(min_over_time({S}{{{J},scope="need",type="bytes"}}[8h]) > 0 and delta({S}{{{J},scope="need",type="bytes"}}[8h]) >= 0)'
          f' * {FJ_ALERT.replace("group_left(label)", "group_left(label)")}'
          f' and on() (sum(rate(syncthing_protocol_recv_bytes_total{{{J}}}[1h])) < 20000)',
          for_="30m", severity="warning",
          summary="Syncthing: папка {{ $labels.label }} 8 часов не может докачать данные",
          description="Остаток к получению не уменьшается 8 часов и входящего трафика почти нет. Скорее всего, нужные файлы есть только на отключённом "
                      "устройстве (телефон, ноутбук) — включить его; иначе смотреть вкладку «Требуют синхронизации» в https://sync.example.com и логи пода."),
    alert("sync-device-offline", "Syncthing: постоянное устройство давно офлайн",
          f'(max_over_time(syncthing_connections_active{{{J}}}[6h]) == 0'
          f' and on(device) avg_over_time((syncthing_connections_active{{{J}}} > bool 0)[7d:5m] offset 6h) > 0.8)'
          f' * {DJ_ALERT.replace("group_left(name)", "group_left(name)")}',
          for_="30m", severity="warning",
          summary="Syncthing: устройство {{ $labels.name }} не на связи больше 6 часов",
          description="Устройство, которое обычно подключено почти всегда (онлайн более 80% времени за неделю), пропало. Постоянными считаются "
                      "только такие устройства, поэтому телефоны и ноутбуки алерт не вызывают. Проверить, включено ли оно и запущен ли Syncthing; "
                      "для постоянных устройств — сеть и питание. Алерт погаснет сам, когда доля онлайна упадёт или устройство вернётся."),
]
write_yaml(os.path.join(HERE, "alerts.yaml"), [rule_group_manifest("syncthing-alerts", NS, FOLDER, rules)], header=HEADER)
