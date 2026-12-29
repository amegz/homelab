#!/usr/bin/env python3
"""Генератор дашбордов и алертов Grafana для хранилища nas: пул ZFS `tank` и SMART дисков.

Запуск: python3 -I apps/zfs-tools/dashboards.py  -> пишет dashboards.yaml и alerts.yaml рядом.
Метрики: job=zfs-exporter (pdf/zfs_exporter) и job=smartctl-exporter-prometheus-smartctl-exporter (namespace monitoring-agents).
Только чтение метрик: ни zpool, ни zfs не вызываются (tank — личный архив владельца).
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../monitoring/dashgen"))
from dash import *  # noqa: E402,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "zfs-tools", "f-storage"
SMART_JOB = 'job="smartctl-exporter-prometheus-smartctl-exporter"'
ZFS_JOB = 'job="zfs-exporter"'
NOISE = ("Time", "__name__", "cluster", "container", "endpoint", "instance", "job", "namespace", "pod",
         "prometheus", "service")


def col(name, unit=None, thresholds=None, decimals=None, mappings=None, bg=False):
    """Переопределение столбца таблицы: единица, раскраска ячейки по порогам, подписи значений."""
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


def order(panel, names):
    panel["transformations"][-1]["options"]["indexByName"] = {n: i for i, n in enumerate(names)}
    return panel


# ====================================================================== ZFS tank
HEALTH_MAP = [{"type": "value", "options": {
    "0": {"text": "ONLINE", "color": GOOD, "index": 0},
    "1": {"text": "DEGRADED", "color": SERIOUS, "index": 1},
    "2": {"text": "FAULTED", "color": CRIT, "index": 2},
    "3": {"text": "OFFLINE", "color": CRIT, "index": 3},
    "4": {"text": "UNAVAIL", "color": CRIT, "index": 4},
    "5": {"text": "REMOVED", "color": CRIT, "index": 5},
    "6": {"text": "SUSPENDED", "color": CRIT, "index": 6}}}]

P = 'pool="tank"'
# Алерты по месту — в абсолютных числах на «доступно владельцу» (архив растёт медленно, проценты сырой ёмкости вводили в заблуждение)
AVAIL = 'zfs_dataset_available_bytes{name="tank"}'
AVAIL_LOW, AVAIL_CRIT = 3 * 2**40, int(1.5 * 2**40)  # 3 ТиБ и 1,5 ТиБ
ALLOC, SIZE, FREE = (f"zfs_pool_allocated_bytes{{{P}}}", f"zfs_pool_size_bytes{{{P}}}", f"zfs_pool_free_bytes{{{P}}}")

z = Dash("ZFS tank", "zfs-tank", tags=["storage", "zfs", "nas"],
         description="Пул tank на nas: здоровье, ёмкость и прогноз заполнения, фрагментация, датасеты и снимки. "
                     "Источник: zfs-exporter. Это личный архив владельца — дашборд только читает метрики.")
z.row("Сводка")
z.add(stat("Здоровье пула", f"zfs_pool_health{{{P}}}", unit="none", mappings=HEALTH_MAP, color_mode="background",
           graph=False, decimals=0, text_size=34,
           description="Состояние пула по zpool: ONLINE — всё хорошо. DEGRADED/FAULTED/UNAVAIL — потерян диск или пул "
                       "недоступен, смотреть `apps/zfs-tools/zt.sh zpool status -v tank`."),
      w=4, h=4)
z.add(stat("Занято", f"100 * {ALLOC} / {SIZE}", unit="percent", decimals=1, thresholds=steps((75, WARN), (85, SERIOUS), (92, CRIT)),
           description="Доля занятого места в пуле (сырая ёмкость, как в zpool list). От 85% скорость записи падает и ZFS "
                       "хуже находит место; алерты смотрят на место, доступное владельцу: warning при < 3 ТиБ, critical при < 1,5 ТиБ."),
      w=4, h=4)
z.add(stat("Свободно в пуле", FREE, unit="bytes", decimals=2,
           description="Свободное место в пуле (сырое, включая паритет), без цветовых порогов. "
                       "Реально доступное для записи место меньше: см. «Доступно владельцу» — по нему работают алерты."),
      w=4, h=4)
z.add(stat("Доступно владельцу", AVAIL, unit="bytes", decimals=2,
           thresholds=inv_steps((AVAIL_CRIT, SERIOUS), (AVAIL_LOW, GOOD), base=CRIT),
           description="Сколько реально можно записать в корневой датасет tank (после паритета RAIDZ и резерва ZFS). "
                       "Это число, на которое надо ориентироваться при копировании больших архивов. "
                       "Цвет: оранжевый — меньше 3 ТиБ (алерт warning), красный — меньше 1,5 ТиБ (алерт critical)."),
      w=4, h=4)
z.add(stat("Полный через", f"clamp_max({FREE} / clamp_min(-deriv({FREE}[7d]), 1) / 86400, 3650)", unit="d", decimals=0,
           thresholds=inv_steps((30, SERIOUS), (90, WARN), (180, GOOD), base=CRIT),
           description="Грубый прогноз: за сколько дней закончится свободное место при темпе последней недели "
                       "(линейно, максимум показывается 3650 дней). Меньше 90 дней — пора чистить или расширять пул."),
      w=4, h=4)
z.add(stat("Фрагментация", f"zfs_pool_fragmentation_ratio{{{P}}}", unit="percentunit", decimals=0,
           thresholds=steps((0.5, WARN), (0.75, CRIT)),
           description="Фрагментация СВОБОДНОГО места (не файлов). До 50% — норма; выше 75% — запись и новые файлы "
                       "замедляются, лечится только освобождением места."),
      w=4, h=4)

z.row("Ёмкость")
z.add(timeseries("Занято и свободно", [(ALLOC, "Занято"), (FREE, "Свободно")], unit="bytes", stack=True, minv=0, fill=40,
                 description="Сырая ёмкость пула: занято + свободно = размер пула. Растущая нижняя часть — норма для архива; "
                 "быстрый рост — повод проверить, кто пишет (Syncthing, SFTP)."), w=8, h=8)
z.add(timeseries("Прогноз заполнения", [(ALLOC, "Занято"),
                                        (f"predict_linear({ALLOC}[7d], 90 * 86400)", "Прогноз через 90 дней"),
                                        (SIZE, "Размер пула")],
                 unit="bytes", minv=0, fill=6,
                 description="Занято сейчас, линейный прогноз на 90 дней вперёд (по неделе до каждой точки) и размер пула. "
                             "Если прогноз упирается в размер пула — место закончится быстрее трёх месяцев."), w=8, h=8)
z.add(timeseries("Прирост за сутки", [(f"deriv({ALLOC}[1d]) * 86400", "Прирост занятого в сутки")], unit="bytes", fill=20,
                 legend="hidden",
                 description="На сколько байт в сутки растёт занятое место (отрицательное — освобождается, например после "
                             "удаления снимка). Для архива типично единицы–десятки ГБ."), w=8, h=8)

z.row("Снимки и датасеты")
z.add(timeseries("Место под снимками", [('sum(zfs_dataset_used_bytes{type="snapshot"})', "Все снимки"),
                                       ('sum(zfs_dataset_used_bytes{type="snapshot",name=~".*@auto-.*"}) or vector(0)',
                                        "Автоснимки (еженедельные)")],
                 unit="bytes", minv=0,
                 description="Сколько места удерживают снимки (то, что освободится при их удалении). Большой рост автоснимка — "
                             "много перезаписей/удалений с момента снимка."), w=8, h=8)
z.add(timeseries("Количество снимков", [('count(zfs_dataset_used_bytes{type="snapshot"})', "Все снимки"),
                                       ('count(zfs_dataset_used_bytes{type="snapshot",name=~".*@auto-.*"}) or vector(0)',
                                        "Автоснимки")],
                 unit="none", decimals=0, minv=0,
                 description="Число снимков. Автоснимки tank@auto-… делаются раз в неделю (вс 03:00 UTC), хранятся 2; "
                             "ноль автоснимков — повод проверить CronJob в namespace zfs-tools."), w=8, h=8)
z.add(timeseries("Изменено с последнего снимка", [(f"zfs_dataset_written_bytes{{name=\"tank\"}}", "tank")],
                 unit="bytes", minv=0, legend="hidden", fill=20,
                 description="Сколько данных записано в корневой датасет после последнего снимка (property written). "
                             "Обнуляется при каждом новом снимке: пила — норма."), w=8, h=8)

z.row("Экспортёр и ограничения")
z.add(state_timeline("Работа экспортёра", [('up{job="zfs-exporter"}', "экспортёр"),
                                          ('zfs_scrape_collector_success', "сборщик {{collector}}")],
                     mappings=up_down_map("OK", "СБОЙ"),
                     description="Опрос zfs-exporter и его сборщиков (pool, dataset-filesystem, dataset-snapshot). "
                                 "СБОЙ — метрики пула не обновляются, алерты по пулу слепы."), w=12, h=6)
z.add(text("Чего экспортёр не показывает",
           "**Нет в метриках** (экспортёр pdf/zfs_exporter их не отдаёт):\n\n"
           "- результат и ход **scrub** (идёт ли, когда был последний, сколько ошибок исправлено);\n"
           "- ошибки **READ / WRITE / CKSUM** по дискам (`zpool status`);\n"
           "- **возраст последнего снимка** (только число и размер снимков).\n\n"
           "**Чем закрыто сейчас:** health пула (DEGRADED при ошибках), SMART дисков (дашборд «Диски (SMART)»). "
           "**План:** метрика результата scrub из `apps/zfs-tools/scripts/scrub.sh` (textfile/Pushgateway) и ошибки по дискам; "
           "до тех пор смотреть вручную `apps/zfs-tools/zt.sh zpool status -v tank`."), w=12, h=6)

z.row("Датасеты")
ZQ = [('zfs_dataset_used_bytes{type="filesystem"}', ""), ('zfs_dataset_referenced_bytes{type="filesystem"}', ""),
      ('zfs_dataset_available_bytes{type="filesystem"}', "")]
z.add(order(table("Датасеты tank", ZQ, unit="bytes", hide=NOISE + ("pool", "type"), sort_by="Занято", desc=True,
                  rename={"name": "Датасет", "Value #A": "Занято", "Value #B": "Данные (referenced)", "Value #C": "Доступно"},
                  overrides=[col("Занято", "bytes", decimals=2), col("Данные (referenced)", "bytes", decimals=2),
                             col("Доступно", "bytes", decimals=2)],
                  description="Все файловые системы пула. Занято включает потомков и снимки; данные архива лежат "
                              "в корневом датасете tank."),
            ["name", "Value #A", "Value #B", "Value #C"]), w=24, h=9)

# ====================================================================== SMART
dev = var_query("dev", "Диск", "label_values(smartctl_device_smart_status, device)")
s = Dash("Диски (SMART)", "smart-disks", tags=["storage", "smart", "nas"], variables=[dev],
         description="SMART всех дисков nas: 8 HDD пула tank и NVMe системы. Источник: smartctl-exporter.")
SJ = SMART_JOB
HDD = 'device!~"nvme.*"'
TEMP = lambda extra="": f'smartctl_device_temperature{{{SJ},temperature_type="current"{extra}}}'
BADSEC = ('smartctl_device_attribute{%s,attribute_name=~"Reallocated_Sector_Ct|Current_Pending_Sector|Offline_Uncorrectable",'
          'attribute_value_type="raw"}' % SJ)

s.row("Сводка")
s.add(stat("Дисков", "smartctl_devices", unit="none", decimals=0, graph=False,
           description="Сколько устройств видит smartctl-exporter на nas (ожидается 9: восемь HDD sda–sdh и NVMe nvme0)."),
      w=4, h=4)
s.add(stat("SMART: отказ", f"count(smartctl_device_smart_status{{{SJ}}} == 0) or vector(0)", unit="none", decimals=0,
           thresholds=steps((1, CRIT)), color_mode="background", graph=False,
           description="Число дисков, у которых общая оценка SMART — FAILED. Любое значение больше нуля — диск надо менять, "
                       "проверить `apps/zfs-tools/zt.sh smartctl -a /dev/sdX`."),
      w=4, h=4)
s.add(stat("Макс. температура HDD", f"max({TEMP(","+HDD)})", unit="celsius", decimals=0,
           thresholds=steps((55, WARN), (60, SERIOUS), (65, CRIT)),
           description="Самый горячий HDD. По паспорту WD Gold/HGST Ultrastar рабочая температура до 60 °C: жёлтый от 55, "
                       "оранжевый от 60, красный от 65 (алерт warning при > 65 °C 30 минут). Долгая жара сокращает жизнь дисков."),
      w=4, h=4)
s.add(stat("Проблемные сектора", f"sum({BADSEC})", unit="none", decimals=0, thresholds=steps((1, SERIOUS)),
           description="Сумма переназначенных, ожидающих и неисправимых секторов по всем HDD. Ноль — норма; "
                       "рост — диск деградирует, готовить замену (алерт warning при > 0)."),
      w=4, h=4)
s.add(stat("Журнал ошибок ATA", f"sum(smartctl_device_error_log_count{{{SJ}}})", unit="none", decimals=0,
           thresholds=steps((1, WARN)),
           description="Накопительное число записей в журнале ошибок SMART у HDD (sdb и sda имеют старые записи; "
                       "smartctl тогда возвращает статус 64). Важен РОСТ числа, а не значение."),
      w=4, h=4)
s.add(stat("Износ NVMe", f'smartctl_device_percentage_used{{{SJ},device=~"nvme.*"}}', unit="percent", decimals=0,
           thresholds=steps((70, WARN), (90, CRIT)),
           description="Использованный ресурс системного NVMe (percentage used из SMART). Растёт медленно; выше 80% — планировать замену."),
      w=4, h=4)

s.row("Температура")
s.add(timeseries("Температура дисков", [(TEMP(',device=~"$dev"'), "{{device}}"),
                                        ("vector(60)", "Предел HDD по паспорту, 60 °C")],
                 unit="celsius", colors=False, legend="table", calcs=["lastNotNull", "max"], minv=30, fill=4, decimals=0,
                 description="Температура каждого диска. Красная пунктирная линия — предельная рабочая температура HDD (60 °C). "
                             "Сейчас большинство HDD выше линии: проверить обдув корпуса NAS."), w=16, h=9)
s.panels[-1]["fieldConfig"]["overrides"].append(
    {"matcher": {"id": "byFrameRefID", "options": "B"},
     "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": CRIT}},
                    {"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [10, 10]}},
                    {"id": "custom.fillOpacity", "value": 0}]})
s.add(bargauge("Температура сейчас", TEMP(), unit="celsius", legend="{{device}}", minv=20, maxv=80, decimals=0,
               thresholds=steps((55, WARN), (60, SERIOUS), (65, CRIT)),
               description="Текущая температура по устройствам. Для HDD: оранжевый от 60 °C (выше паспорта), красный от 65 °C. "
                           "NVMe допускает больше (рабочий предел 100 °C), его цвет ориентировочный."), w=8, h=9)

s.row("Сектора и ошибки")
s.add(timeseries("Проблемные сектора",
                 [(f'sum(smartctl_device_attribute{{{SJ},attribute_name="Reallocated_Sector_Ct",attribute_value_type="raw",device=~"$dev"}})',
                   "Переназначенные"),
                  (f'sum(smartctl_device_attribute{{{SJ},attribute_name="Current_Pending_Sector",attribute_value_type="raw",device=~"$dev"}})',
                   "Ожидают переназначения"),
                  (f'sum(smartctl_device_attribute{{{SJ},attribute_name="Offline_Uncorrectable",attribute_value_type="raw",device=~"$dev"}})',
                   "Неисправимые (offline)")],
                 unit="none", decimals=0, minv=0, legend="list",
                 description="Суммы SMART-атрибутов 5, 197 и 198 по выбранным дискам. Три нулевые линии — здоровое состояние. "
                             "Любая ненулевая — диск начал терять секторы."), w=12, h=7)
s.add(timeseries("Журнал ошибок ATA по дискам", [(f'smartctl_device_error_log_count{{{SJ},device=~"$dev"}}', "{{device}}")],
                 unit="none", decimals=0, minv=0, colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Накопительный счётчик записей в журнале ошибок SMART. Горизонтальная линия — старые записи; "
                             "ступенька вверх — новая ошибка, смотреть `zt.sh smartctl -l error /dev/sdX`."), w=12, h=7)

s.row("NVMe (система nas)")
NV = f'{SJ},device=~"nvme.*"'
s.add(stat("Запас ёмкости", f"smartctl_device_available_spare{{{NV}}}", unit="percent", decimals=0,
           thresholds=inv_steps((33, WARN), (90, GOOD), base=CRIT),
           description="Available spare — оставшийся резерв блоков NVMe. Контроллер сигналит при падении ниже порога "
                       "(у этого диска 32%); жёлтый от 33%, зелёный от 90%."), w=4, h=4)
s.add(stat("Ошибки носителя", f"smartctl_device_media_errors{{{NV}}}", unit="none", decimals=0, thresholds=steps((1, CRIT)),
           color_mode="background", graph=False,
           description="Media and data integrity errors NVMe. Любое значение больше нуля — диск не может надёжно хранить данные."),
      w=4, h=4)
s.add(stat("Критич. предупреждения", f"smartctl_device_critical_warning{{{NV}}}", unit="none", decimals=0,
           thresholds=steps((1, CRIT)), color_mode="background", graph=False,
           description="Битовая маска critical warning NVMe: 0 — всё нормально; любое другое значение — резерв, температура "
                       "или режим «только чтение» требуют внимания."), w=4, h=4)
s.add(stat("Температура NVMe", f'smartctl_device_temperature{{{NV},temperature_type="current"}}', unit="celsius", decimals=0,
           thresholds=steps((65, WARN), (80, CRIT)),
           description="Температура NVMe. Рабочий предел 100 °C, критический 110 °C; продолжительные 65 °C+ — повод проверить охлаждение."),
      w=4, h=4)
s.add(stat("Записано за всё время", f"smartctl_device_bytes_written{{{NV}}}", unit="bytes", decimals=1, graph=False,
           description="Всего записано на NVMe (host writes). Сравнивать с заявленным ресурсом TBW производителя."), w=4, h=4)
s.add(stat("Прочитано за всё время", f"smartctl_device_bytes_read{{{NV}}}", unit="bytes", decimals=1, graph=False,
           description="Всего прочитано с NVMe (host reads)."), w=4, h=4)

s.row("Диски подробно")
BY = "max by (device)"
JOIN = " * on(device) group_left(model_name) smartctl_device{device=~\"$dev\"}"
AT = lambda n: (f'{BY}(smartctl_device_attribute{{{SJ},attribute_name="{n}",attribute_value_type="raw",device=~"$dev"}})' + JOIN)
SQ = [(f'{BY}(smartctl_device_smart_status{{{SJ},device=~"$dev"}})' + JOIN, ""),
      (f'{BY}(smartctl_device_temperature{{{SJ},temperature_type="current",device=~"$dev"}})' + JOIN, ""),
      (f'{BY}(smartctl_device_power_on_seconds{{{SJ},device=~"$dev"}})' + JOIN, ""),
      (f'{BY}(smartctl_device_power_cycle_count{{{SJ},device=~"$dev"}})' + JOIN, ""),
      (AT("Reallocated_Sector_Ct"), ""), (AT("Current_Pending_Sector"), ""), (AT("Offline_Uncorrectable"), ""),
      (f'{BY}(smartctl_device_error_log_count{{{SJ},device=~"$dev"}})' + JOIN, "")]
bad = steps((1, SERIOUS))
s.add(order(table("Таблица дисков", SQ, hide=NOISE, sort_by="Диск", desc=False,
                  rename={"device": "Диск", "model_name": "Модель", "Value #A": "SMART", "Value #B": "Температура",
                          "Value #C": "Наработка", "Value #D": "Включений", "Value #E": "Переназначено",
                          "Value #F": "Ожидают", "Value #G": "Неисправимых", "Value #H": "Журнал ошибок"},
                  overrides=[col("SMART", mappings=[{"type": "value", "options": {
                                 "1": {"text": "PASSED", "color": GOOD, "index": 0},
                                 "0": {"text": "FAILED", "color": CRIT, "index": 1}}}], thresholds=inv_steps((1, GOOD))),
                             col("Температура", "celsius", steps((55, WARN), (60, SERIOUS), (65, CRIT)), 0),
                             col("Наработка", "s", decimals=1), col("Включений", "none", decimals=0),
                             col("Переназначено", "none", bad, 0), col("Ожидают", "none", bad, 0),
                             col("Неисправимых", "none", bad, 0), col("Журнал ошибок", "none", steps((1, WARN)), 0)],
                  description="Сводка по каждому диску (HDD тут же: sda–sdh). Наработка у старых дисков — годы; "
                              "красные ячейки секторов — деградация; журнал ошибок смотреть по приросту. "
                              "У NVMe нет атрибутов секторов — пустые ячейки."),
            ["device", "model_name", "Value #A", "Value #B", "Value #C", "Value #D", "Value #E", "Value #F", "Value #G",
             "Value #H"]), w=24, h=9)

# ====================================================================== алерты
zfs_rules = [
    alert("zfs-pool-health", "ZFS: пул не ONLINE", 'zfs_pool_health != 0', "2m", "critical",
          "ZFS: пул {{ $labels.pool }} не в состоянии ONLINE",
          "zfs_pool_health != 0: 1=DEGRADED, 2=FAULTED, 3=OFFLINE, 4=UNAVAIL, 5=REMOVED, 6=SUSPENDED. Что делать: "
          "`apps/zfs-tools/zt.sh zpool status -v tank` (только чтение) — какой диск потерян; проверить SMART диска (дашборд "
          "«Диски (SMART)»), кабель/питание. Не делать zpool replace/clear без решения владельца."),
    alert("zfs-pool-free-low", "ZFS: мало свободного места", f'{AVAIL} < {AVAIL_LOW} and {AVAIL} >= {AVAIL_CRIT}', "1h",
          "warning", "ZFS: в пуле {{ $labels.pool }} владельцу доступно меньше 3 ТиБ",
          "Для записи в tank доступно меньше 3 ТиБ. Что делать: оценить рост на дашборде "
          "«ZFS tank», убрать лишнее (старые снимки)."),
    alert("zfs-pool-free-crit", "ZFS: места почти нет", f'{AVAIL} < {AVAIL_CRIT}', "30m", "critical",
          "ZFS: в пуле {{ $labels.pool }} владельцу доступно меньше 1,5 ТиБ",
          "Критично мало места: запись замедляется, возможны ошибки ENOSPC у SFTP/Syncthing. Что делать немедленно: остановить "
          "крупные записи, освободить место (снимки, ненужные архивы)."),
    alert("zfs-pool-readonly", "ZFS: пул только для чтения", 'zfs_pool_readonly == 1', "5m", "critical",
          "ZFS: пул {{ $labels.pool }} переведён в режим только чтения",
          "Пул смонтирован read-only (после ошибок, при импорте readonly=on или по решению владельца). SFTP и Syncthing не смогут "
          "писать. Что делать: `zt.sh zpool status -v tank`, `zt.sh zpool get readonly tank`; причины — в журнале ядра nas."),
    alert("zfs-fill-forecast", "ZFS: заполнение в ближайший месяц",
          f'{FREE} / (-deriv({FREE}[7d])) < 30 * 86400 and deriv({FREE}[7d]) < 0', "6h", "warning",
          "ZFS: пул {{ $labels.pool }} заполнится меньше чем за 30 дней",
          "При темпе последней недели свободное место закончится за месяц. Что делать: проверить, что именно растёт "
          "(Syncthing/SFTP), убрать лишнее или расширить пул."),
    alert("zfs-no-auto-snapshots", "ZFS: нет автоснимков",
          '(count(zfs_dataset_used_bytes{type="snapshot",name=~"tank@auto-.*"}) or vector(0)) < 1', "1h", "warning",
          "ZFS: у tank нет еженедельных автоснимков",
          "CronJob снимков (вс 03:00 UTC, хранятся 2) не создал ни одного tank@auto-…. Что делать: "
          "`kubectl -n zfs-tools get cronjob,job` и логи последнего Job."),
    alert("zfs-exporter-missing", "ZFS: нет метрик экспортёра", f'absent(up{{{ZFS_JOB}}} == 1)', "15m", "warning",
          "ZFS: zfs-exporter не отдаёт метрики",
          "Без экспортёра алерты по пулу слепы. Что делать: `kubectl -n zfs-tools get pods`, логи zfs-exporter; "
          "toolbox-под должен работать (`zt.sh up`)."),
]
smart_rules = [
    alert("smart-status-failed", "SMART: диск в состоянии FAILED", 'smartctl_device_smart_status == 0', "5m", "critical",
          "SMART: диск {{ $labels.device }} не прошёл самооценку (FAILED)",
          "SMART overall-health = FAILED: диск предсказывает отказ. Что делать: `apps/zfs-tools/zt.sh smartctl -a /dev/{{ $labels.device }}`, "
          "убедиться, что пул ONLINE и копии важных данных есть, заказать замену (замену делает владелец)."),
    alert("smart-hdd-temp-high", "SMART: HDD перегрет",
          'smartctl_device_temperature{temperature_type="current",device!~"nvme.*"} > 65 and '
          'smartctl_device_temperature{temperature_type="current",device!~"nvme.*"} <= 70', "30m", "warning",
          "SMART: диск {{ $labels.device }} уже 30 минут горячее 65 °C",
          "Паспортный предел WD Gold / HGST Ultrastar — 60 °C; постоянные 65 °C+ сокращают срок службы. Что делать: проверить "
          "вентиляторы и пыль в корпусе NAS, обдув дисковой корзины, нагрузку (scrub)."),
    alert("smart-hdd-temp-crit", "SMART: HDD сильно перегрет",
          'smartctl_device_temperature{temperature_type="current",device!~"nvme.*"} > 70', "10m", "critical",
          "SMART: диск {{ $labels.device }} горячее 70 °C",
          "Выше 70 °C — вне допустимого диапазона, риск отказа и ошибок чтения. Что делать срочно: охлаждение корпуса, "
          "остановить нагрузку (scrub/копирование), при необходимости выключить NAS."),
    alert("smart-bad-sectors", "SMART: сектора с проблемами",
          'sum by (device, attribute_name) (smartctl_device_attribute{attribute_name=~"Reallocated_Sector_Ct|Current_Pending_Sector|'
          'Offline_Uncorrectable",attribute_value_type="raw"}) > 0', "15m", "warning",
          "SMART: на {{ $labels.device }} {{ $labels.attribute_name }} больше нуля",
          "Диск начал терять секторы (переназначенные / ожидающие / неисправимые). Что делать: `zt.sh smartctl -a /dev/{{ $labels.device }}`, "
          "следить за ростом; при росте готовить замену до отказа, пул лучше проверить scrub'ом (ночью)."),
    alert("smart-nvme-wear", "SMART: износ NVMe", 'smartctl_device_percentage_used > 80', "1h", "warning",
          "SMART: NVMe {{ $labels.device }} израсходовал больше 80% ресурса",
          "На NVMe лежат состояние Talos/приложений nas (/var/lib/…). Что делать: планировать замену диска и проверить свежесть "
          "резервных копий состояния."),
    alert("smart-nvme-spare", "SMART: резерв NVMe на исходе",
          'smartctl_device_available_spare <= smartctl_device_available_spare_threshold + 20', "1h", "warning",
          "SMART: у NVMe {{ $labels.device }} остаётся мало резервных блоков",
          "Available spare приблизился к порогу контроллера (у диска 32%). Что делать: диск скоро перейдёт в режим только чтения — "
          "готовить замену и копии состояния."),
    alert("smart-nvme-critical", "SMART: NVMe сообщает об ошибках",
          'smartctl_device_critical_warning > 0 or increase(smartctl_device_media_errors[1d]) > 0', "10m", "critical",
          "SMART: NVMe {{ $labels.device }} — critical warning или ошибки носителя",
          "Контроллер NVMe сообщает о критическом предупреждении или появились media errors. Что делать: "
          "`zt.sh smartctl -a /dev/{{ $labels.device }}`, срочно проверить копии данных nas, готовить замену."),
    alert("smart-exporter-missing", "SMART: нет метрик smartctl", f'absent(up{{{SMART_JOB}}} == 1)', "15m", "warning",
          "SMART: smartctl-exporter не отдаёт метрики",
          "Без него не работают алерты по дискам. Что делать: `kubectl -n monitoring-agents get pods -o wide` (под должен "
          "быть на nas, он privileged), логи экспортёра."),
]

hdr = ("Дашборды хранилища nas: «ZFS tank» (zfs-tank) и «Диски (SMART)» (smart-disks), папка Grafana f-storage.\n"
       "Сгенерировано apps/zfs-tools/dashboards.py — НЕ ПРАВИТЬ РУКАМИ, править генератор и запускать: "
       "python3 -I apps/zfs-tools/dashboards.py\n"
       "Применяет apps/monitoring/dashboards.sh.")
write_yaml(os.path.join(HERE, "dashboards.yaml"),
           [z.manifest(NS, FOLDER), s.manifest(NS, FOLDER)], header=hdr)
write_yaml(os.path.join(HERE, "alerts.yaml"),
           [rule_group_manifest("zfs-tank-alerts", NS, FOLDER, zfs_rules),
            rule_group_manifest("smart-disks-alerts", NS, FOLDER, smart_rules)],
           header=hdr.replace("Дашборды хранилища nas: «ZFS tank» (zfs-tank) и «Диски (SMART)» (smart-disks), папка Grafana f-storage.",
                              "Алерты хранилища nas: пул ZFS tank и SMART дисков, папка Grafana f-storage."))
