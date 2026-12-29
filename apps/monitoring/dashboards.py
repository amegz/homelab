#!/usr/bin/env python3
"""Генератор дашбордов и алертов Grafana для самого мониторинга и внешней доступности сервисов. Пишет dashboards.yaml и alerts.yaml рядом.
Запуск: python3 -I apps/monitoring/dashboards.py   (правила оформления — apps/monitoring/dashgen/README.md)

Дашборды (папка f-observability, namespace monitoring):
  obs-availability — «Доступность сервисов»: blackbox-пробы с n3 (probe-https, probe-imap, probe-tcp), срок TLS, TCP-порты;
  obs-monitoring   — «Мониторинг: VictoriaMetrics, vmagent, Grafana»: приём, серии, прогноз заполнения тома, сбор, алертинг, рестарты операторов;
  obs-targets      — «Цели сбора (targets)»: up/down по job, нагрузка скрейпа, таблица целей.
Алерты (группа obs-alerts): цели сбора, внешние пробы, сроки TLS, место и здоровье VictoriaMetrics/vmagent.
Не алертим на узлы/поды/PVC/Cilium/Longhorn/CNPG — это зоны других компонентов. Почтовые порты 143/465/587 и git ssh :22 ведут
агенты почты/GitLab (исключены из TCP-правила здесь).

ВАЖНО: если нода nas выключена, VictoriaMetrics и Grafana тоже недоступны, и эти алерты молчат.
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "dashgen"))
from dash import *  # noqa: E402,F401,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS = "monitoring"
FOLDER = "f-observability"

GIB = 1024 ** 3
BUDGET = 40 * GIB                 # VM_STORAGE_SIZE=40Gi (cluster.env); том nas-local не расширяется
VM = 'job="vmsingle-vm"'
AGENTS = 'job=~"vmagent-agent|vmagent-cp"'
# Короткое имя цели для легенды: без https:// и пути («git.example.com»), TCP-цели остаются «host:port»
TARGET = 'label_replace({m}, "t", "$1", "instance", "(?:https://)?([^/]+).*")'
SIZE = f'sum(vm_data_size_bytes{{{VM}}})'                       # всё, что VM занимает на томе (данные + индекс)
ACTIVE = f'sum(vm_cache_entries{{{VM},type="storage/hour_metric_ids"}})'   # активные серии за последний час
# Секунд до заполнения 40 ГиБ при текущем росте (тренд за 3 суток по часовым точкам); серия есть только при росте размера
SECS_LEFT = f'(({BUDGET} - {SIZE}) / (deriv({SIZE}[3d:1h]) > 0))'

HTTPS = 'job="probe-https"'
KEY_SITES = "https://(git|registry|m|mailadmin|home)[.]homelab[.]tv/.*"      # ключевые сайты: от них зависят почта, код и вход во все панели
OP_RESTARTS = ('kube_pod_container_status_restarts_total{exported_namespace="monitoring",'
               'exported_container=~"operator|grafana-operator"}')


def with_legend(panel, legend):
    """stat() не умеет легенду: нужна, когда запрос возвращает несколько серий (по плитке на серию)."""
    panel["targets"][0]["legendFormat"] = legend
    return panel


def cell(kind, **extra):
    return {"id": "custom.cellOptions", "value": {"type": kind, **extra}}


def col(name, *props):
    return {"matcher": {"id": "byName", "options": name}, "properties": list(props)}


# ======================================================================================= 1. Доступность сервисов
d1 = Dash("Доступность сервисов", "obs-availability", tags=["observability", "probes"], time_from="now-24h",
          description="Внешние blackbox-пробы с ноды n3: HTTPS всех публичных адресов, TCP-порты почты, git ssh, SFTP, Plex, Syncthing; срок TLS-сертификатов.")

d1.row("Сводка")
d1.add(stat("Целей UP", 'sum(probe_success)', unit="none", decimals=0,
            description="Сколько внешних проб сейчас успешно (HTTPS отвечает допустимым кодом, TCP-порт принимает соединение). Должно быть равно «Всего целей».",
            thresholds=steps(base=GOOD)), w=4, h=4)
d1.add(stat("Целей DOWN", 'count(probe_success == 0) or vector(0)', unit="none", decimals=0,
            description="Сколько целей не отвечает прямо сейчас. Любое значение больше 0 — повод заглянуть в «ленту аптайма» ниже.",
            thresholds=steps((1, CRIT)), graph=False), w=4, h=4)
d1.add(stat("Всего целей", 'count(probe_success)', unit="none", decimals=0,
            description="Сколько адресов проверяет blackbox (12 HTTPS, IMAP-баннер и 7 TCP-портов). Спад числа — пробы пропали (blackbox на n3 недоступен)."),
       w=4, h=4)
d1.add(stat("Доступность за 24 ч", 'avg(avg_over_time(probe_success[24h])) * 100', unit="percent", decimals=2,
            description="Доля успешных проб за сутки по всем целям. Норма — выше 99,9%; ниже 99% — что-то лежало заметное время.",
            thresholds=inv_steps((99, WARN), (99.9, GOOD)), graph=False), w=4, h=4)
d1.add(stat("Самый медленный ответ HTTPS", f'max(probe_duration_seconds{{{HTTPS}}})', unit="s", decimals=2,
            description="Максимальное время полного запроса среди HTTPS-целей. Обычно до 0,5 с; GitLab и реестр иногда отвечают 1–5 с. Больше 5 с — перегружен сервер или канал.",
            thresholds=steps((2, WARN), (5, CRIT))), w=4, h=4)
d1.add(stat("Ближайший сертификат", f'min(probe_ssl_earliest_cert_expiry{{{HTTPS}}} - time()) / 86400',
            unit="suffix:дн", decimals=0,
            description="Через сколько дней истекает самый скорый TLS-сертификат. cert-manager обновляет за 30 дней; меньше 14 — продление застряло, меньше 5 — срочно.",
            thresholds=inv_steps((5, SERIOUS), (14, WARN), (30, GOOD)), graph=False), w=4, h=4)

d1.row("Лента аптайма")
d1.add(state_timeline("Состояние по целям",
                      [(TARGET.format(m="probe_success"), "{{t}}")],
                      description="Зелёная полоса — цель отвечает, красная — недоступна; по строке на цель, период — как выбран вверху (по умолчанию сутки). "
                                  "Короткие разрывы по 1–2 минуты у git и реестра бывают при перезапусках; длинная красная полоса — авария."),
       w=24, h=13)

d1.row("HTTPS и сертификаты")
code_map = [{"type": "range", "options": {"from": 200, "to": 399, "result": {"color": GOOD, "index": 0}}},
            {"type": "value", "options": {"401": {"color": GOOD, "index": 1}, "403": {"color": GOOD, "index": 2},
                                          "0": {"text": "нет ответа", "color": CRIT, "index": 3}}},
            {"type": "range", "options": {"from": 400, "to": 999, "result": {"color": CRIT, "index": 4}}}]
d1.add(table("Коды ответов HTTPS",
             [f'probe_http_status_code{{{HTTPS}}}', f'probe_success{{{HTTPS}}}', f'probe_duration_seconds{{{HTTPS}}}'],
             description="Код ответа сайта и время запроса. 302/307 у панелей — нормальный переход на вход через GitLab, 401 у реестра — нормальное требование логина. "
                         "Красным — коды 4xx/5xx и отсутствие ответа.",
             hide=("Time", "__name__", "job", "cluster", "prometheus"),
             rename={"instance": "Адрес", "Value #A": "Код", "Value #B": "Статус", "Value #C": "Время"},
             sort_by="Адрес", desc=False,
             overrides=[col("Код", {"id": "mappings", "value": code_map}, cell("color-text"), {"id": "unit", "value": "none"}),
                        col("Статус", {"id": "mappings", "value": up_down_map()}, cell("color-background"),
                            {"id": "unit", "value": "none"}, {"id": "custom.width", "value": 90}),
                        col("Время", {"id": "unit", "value": "s"}, {"id": "decimals", "value": 2},
                            {"id": "thresholds", "value": steps((2, WARN), (5, CRIT))}, cell("color-text"),
                            {"id": "custom.width", "value": 90})]),
       w=12, h=10)
d1.add(bargauge("Срок TLS-сертификатов",
                'sort(' + TARGET.format(m=f'(probe_ssl_earliest_cert_expiry{{{HTTPS}}} - time()) / 86400') + ')',
                unit="suffix:дн", legend="{{t}}", decimals=0,
                description="Дней до истечения сертификата, по возрастанию (скорее всего истекающие сверху). Красный — меньше 5 дней, оранжевый — меньше 14, "
                            "жёлтый — меньше 30 (cert-manager уже должен был продлить). Алерты: предупреждение при 14 днях, авария при 5.",
                thresholds=inv_steps((5, SERIOUS), (14, WARN), (30, GOOD)), minv=0, maxv=90), w=12, h=10)
d1.add(timeseries("Задержка ответа HTTPS", [(TARGET.format(m=f'probe_duration_seconds{{{HTTPS}}}'), "{{t}}")], unit="s", decimals=2,
                  colors=False, legend="table", calcs=["lastNotNull", "max"], fill=6, line=1,
                  description="Полное время запроса (DNS, соединение, TLS, ответ) с ноды n3 до каждого сайта. Фон — до 0,5 с; "
                              "постоянно выше 2 с — нагрузка на сервер или канал, одиночные всплески до 5 с у GitLab и реестра нормальны."),
       w=12, h=10)
d1.add(timeseries("Из чего складывается задержка", [(f'avg by (phase) (probe_http_duration_seconds{{{HTTPS}}})', "{{phase}}")],
                  unit="s", decimals=3, stack=True, colors=False, legend="list",
                  description="Среднее по всем HTTPS-целям по фазам: resolve — DNS, connect — TCP, tls — рукопожатие, processing — ожидание ответа сервера, "
                              "transfer — загрузка тела. Рост processing — тормозит приложение, рост resolve/connect — проблемы сети или DNS."),
       w=12, h=10)

d1.row("TCP-порты")
d1.add(with_legend(stat("Порты", 'probe_success{job=~"probe-tcp|probe-imap"}', unit="none", color_mode="background", graph=False,
                        mappings=up_down_map("ОТКРЫТ", "ЗАКРЫТ"), thresholds=steps((1, GOOD), base=CRIT),
                        description="Порт принимает соединение: почта 143 (IMAP, с проверкой баннера), 465, 587; git ssh 22; SFTP 2222 (через n3 и прямо на nas); "
                                    "Plex 24400; Syncthing 22000. Красная плитка — порт недоступен снаружи."),
                   "{{instance}}"), w=24, h=5)
d1.add(timeseries("Время TCP-подключения", [('probe_duration_seconds{job=~"probe-tcp|probe-imap"}', "{{instance}}")], unit="s", decimals=3,
                  colors=False, legend="table", calcs=["lastNotNull", "max"], fill=6, line=1,
                  description="Время установки соединения с портом с ноды n3 (для 143 — вместе с ожиданием баннера). Норма — десятки миллисекунд; "
                              "рост до секунд — потери на канале или перегрузка."),
       w=12, h=10)
d1.add(bargauge("Аптайм целей за 24 ч", 'sort(avg_over_time(probe_success[24h]) * 100)', unit="percent", decimals=2,
                legend="{{instance}}", thresholds=inv_steps((99, WARN), (99.9, GOOD)), minv=90, maxv=100,
                description="Доля успешных проб за сутки по каждой цели, худшие сверху. Минута простоя из 1440 — это 99,93%. "
                            "Ниже 99% — цель заметно лежала."),
       w=12, h=10)

# ======================================================================================= 2. Мониторинг
d2 = Dash("Мониторинг: VictoriaMetrics, vmagent, Grafana", "obs-monitoring", tags=["observability", "victoriametrics", "grafana"],
          description="Здоровье самого мониторинга: приём и серии VictoriaMetrics, прогноз заполнения тома (40 ГиБ, 12 мес.), сбор vmagent, алертинг Grafana, рестарты операторов.")

d2.row("Сводка")
d2.add(stat("VictoriaMetrics", f'up{{{VM}}}', unit="none", mappings=up_down_map(), thresholds=steps((1, GOOD), base=CRIT),
            description="Хранилище метрик на nas отвечает на скрейп. DOWN — метрики не пишутся; алерт «VictoriaMetrics недоступна».", graph=False),
       w=4, h=4)
d2.add(stat("Приём, сэмплов/с", f'sum(rate(vm_rows_inserted_total{{{VM}}}[$__rate_interval]))', unit="ops", decimals=0,
            description="Скорость записи точек в хранилище (сейчас около 9 тыс./с от двух сборщиков). Резкий спад — перестали собираться цели; рост — "
                        "новая нагрузка (проверьте дашборд «Цели сбора»)."), w=4, h=4)
d2.add(stat("Активные серии", ACTIVE, unit="short", decimals=0,
            description="Сколько временных рядов получало данные за последний час. Сейчас около 190 тыс.; на 2 ГиБ памяти VM комфортно до ~1 млн. "
                        "Жёлтый — выше 600 тыс., красный — выше 1 млн.",
            thresholds=steps((600000, WARN), (1000000, CRIT))), w=4, h=4)
d2.add(stat("Том заполнен", f'{SIZE} / {BUDGET} * 100', unit="percent", decimals=1,
            description="Данные VictoriaMetrics относительно тома 40 ГиБ (VM_STORAGE_SIZE). Том nas-local не расширяется: при приближении к 90% его пересоздают больше.",
            thresholds=steps((70, WARN), (90, CRIT))), w=4, h=4)
d2.add(stat("Места хватит на", f'clamp_max({SECS_LEFT} / 86400, 999) or vector(999)', unit="suffix:дн", decimals=0,
            description="Через сколько суток закончится том при текущем росте (тренд за 3 суток), максимум показывает 999. "
                        "Алерты: предупреждение при менее 30 суток, авария при менее 7.",
            thresholds=inv_steps((7, WARN), (30, GOOD)), graph=False), w=4, h=4)
d2.add(stat("Рестарты операторов, 24 ч", f'sum(increase({OP_RESTARTS}[24h]))', unit="none", decimals=0,
            description="Сколько раз за сутки перезапускались vm-operator и grafana-operator. Оба теряют аренду лидера (leader election), "
                        "когда apiserver на m отвечает дольше 5 с. Работе не мешает, но говорит о перегрузке control plane.",
            thresholds=steps((3, WARN), (10, CRIT)), graph=False), w=4, h=4)

d2.row("Хранилище VictoriaMetrics")
d2.add(timeseries("Размер данных по типам", [(f'sum by (type) (vm_data_size_bytes{{{VM}}})', "{{type}}")], unit="bytes", decimals=1,
                  stack=True, colors=False, legend="table", calcs=["lastNotNull"],
                  description="Из чего состоит занятое место: storage/big и storage/small — сами точки, indexdb — индекс серий. "
                              "Индекс растёт от churn (появления новых серий), а не от объёма точек."),
       w=12, h=9)
d2.add(timeseries("Заполнение тома: сейчас и прогноз", [(f'{SIZE} / {BUDGET} * 100', "сейчас"),
                                                         (f'predict_linear({SIZE}[3d:1h], 30 * 86400) / {BUDGET} * 100', "через 30 суток (по тренду 3 суток)")],
                  unit="percent", decimals=1, minv=0, legend="list",
                  description="Доля тома 40 ГиБ: фактическая и линейный прогноз на 30 суток вперёд, пересчитанный в каждой точке. "
                              "Прогноз выше 100% — том закончится раньше месяца. Ретеншн 12 месяцев, поэтому рост со временем замедлится."),
       w=12, h=9)

d2.row("Приём, churn и запросы")
d2.add(timeseries("Приём по сборщикам", [(f'sum by (job) (rate(vmagent_remotewrite_rows_pushed_after_relabel_total{{{AGENTS}}}[$__rate_interval]))', "{{job}}")],
                  unit="ops", decimals=0, stack=True, colors=False, legend="list",
                  description="Сколько точек в секунду отправляет каждый сборщик: vmagent-agent (весь кластер) и vmagent-cp (control plane на m, apiserver)."),
       w=6, h=8)
d2.add(timeseries("Churn: новых серий в час", [(f'sum(increase(vm_new_timeseries_created_total{{{VM}}}[1h]))', "новых за час"),
                                              (f'0.1 * {ACTIVE}', "порог алерта (10% активных)")],
                  unit="short", decimals=0, legend="list",
                  description="Сколько новых рядов появляется за час. Всплески — деплои и перезапуски подов (у них новые метки). "
                              "Устойчиво выше порога — высокий churn, растёт индекс и память."),
       w=6, h=8)
d2.add(timeseries("Задержка запросов, p99",
                  [(f'max by (path) (vm_request_duration_seconds{{{VM},quantile="0.99",path=~"/api/v1/(query|query_range|series)"}})', "{{path}}")],
                  unit="s", decimals=3, colors=False, legend="list",
                  description="99-й перцентиль времени ответа VictoriaMetrics на запросы Grafana и алертов. Норма — десятки миллисекунд; "
                              "секунды — тяжёлые запросы (длинный период, regex по тысячам серий)."),
       w=6, h=8)
d2.add(timeseries("Медленные запросы и вставки", [(f'increase(vm_slow_queries_total{{{VM}}}[1h])', "медленные запросы за час"),
                                                  (f'increase(vm_slow_row_inserts_total{{{VM}}}[1h])', "медленные вставки за час")],
                  unit="short", decimals=0, legend="list",
                  description="Запросы дольше порога VM (по умолчанию 5 с) и вставки, которым пришлось создавать новую серию (медленный путь). "
                              "Вставки растут вместе с churn; медленные запросы — повод упростить панель или алерт."),
       w=6, h=8)

d2.row("Сбор (vmagent)")
d2.add(timeseries("Ошибки скрейпа в минуту",
                  [(f'sum by (job) (rate(vm_promscrape_scrapes_failed_total{{{AGENTS}}}[$__rate_interval])) * 60', "{{job}}: ошибки"),
                   (f'sum by (job) (rate(vm_promscrape_scrapes_timed_out_total{{{AGENTS}}}[$__rate_interval])) * 60', "{{job}}: таймауты")],
                  unit="short", decimals=2, colors=False, legend="list",
                  description="Неудачные и просроченные скрейпы по сборщикам. Редкие единицы — перезапуски целей (поды-однодневки); "
                              "устойчивая полка — цель недоступна, смотрите дашборд «Цели сбора»."),
       w=8, h=8)
d2.add(timeseries("Очередь на диске vmagent", [(f'vmagent_remotewrite_pending_data_bytes{{{AGENTS}}}', "{{job}}")],
                  unit="bytes", decimals=1, colors=False, legend="list",
                  description="Данные, которые vmagent не успел отправить в VictoriaMetrics и держит на диске. Должно быть около нуля; "
                              "рост — хранилище недоступно или не справляется. Алерт при более 64 МиБ в течение 10 минут."),
       w=8, h=8)
d2.add(timeseries("Потери и повторы отправки",
                  [(f'sum by (job) (rate(vmagent_remotewrite_packets_dropped_total{{{AGENTS}}}[$__rate_interval])) * 60', "{{job}}: отброшено пакетов"),
                   (f'sum by (job) (rate(vmagent_remotewrite_retries_count_total{{{AGENTS}}}[$__rate_interval])) * 60', "{{job}}: повторы")],
                  unit="short", decimals=2, colors=False, legend="list",
                  description="Пакеты, отброшенные при переполнении очереди (потеря данных), и повторные попытки отправки. В норме обе линии на нуле; "
                              "любые отброшенные пакеты — алерт."),
       w=8, h=8)

d2.row("Grafana и операторы")
http = timeseries("HTTP-запросы Grafana",
                  [('sum by (class) (label_replace(rate(grafana_http_request_duration_seconds_count{job="monitoring/grafana",status_code=~"[1-5].."}[$__rate_interval]), '
                    '"class", "${1}xx", "status_code", "(.).*"))', "{{class}}")],
                  unit="reqps", decimals=2, stack=True, colors=False, legend="list",
                  description="Запросы к Grafana по классам ответов (панели, API, обновление дашбордов операторами). "
                              "Рост 5xx — ошибки самой Grafana или её БД; 4xx — устаревшие вкладки, отказы входа.")
http["fieldConfig"]["overrides"] = [
    {"matcher": {"id": "byName", "options": "5xx"}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": CRIT}}]},
    {"matcher": {"id": "byName", "options": "4xx"}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": WARN}}]}]
d2.add(http, w=8, h=8)

alerting = stat("Алертинг Grafana", 'grafana_stat_totals_alert_rules', unit="none", decimals=0, graph=False, color_mode="background",
                description="Правил алертов в Grafana (число правил), сработавших прямо сейчас и ошибки отправки уведомлений за сутки. "
                            "Если правил 0 — дашборды применены, а группы алертов (alerts.yaml) нет. Ошибки доставки — Telegram недоступен или неверен токен/чат.")
alerting["targets"] = [target('grafana_stat_totals_alert_rules', "правил", ref="A"),
                       target('sum(grafana_alerting_alerts{state="alerting"})', "сработало сейчас", ref="B"),
                       target('sum(increase(grafana_alerting_notifications_failed_total[24h])) or vector(0)', "ошибки доставки, 24 ч", ref="C")]
alerting["fieldConfig"]["overrides"] = [
    {"matcher": {"id": "byFrameRefID", "options": ref},
     "properties": [{"id": "thresholds", "value": steps((1, CRIT))}, {"id": "color", "value": {"mode": "thresholds"}}]}
    for ref in ("B", "C")]
d2.add(alerting, w=8, h=8)
d2.add(timeseries("Рестарты операторов (накопительно)",
                  [(f'sum(kube_pod_container_status_restarts_total{{exported_namespace="monitoring",exported_container="operator"}})', "vm-operator"),
                   (f'sum(kube_pod_container_status_restarts_total{{exported_namespace="monitoring",exported_container="grafana-operator"}})', "grafana-operator")],
                  unit="short", decimals=0, legend="list", fill=4,
                  description="Счётчик перезапусков операторов VictoriaMetrics и Grafana с момента создания пода. Ступеньки — рестарты по ошибке "
                              "«leader election lost»: запрос аренды к apiserver (10.96.0.1 на m) не укладывается в 5 с. Причина — теснота на control plane."),
       w=8, h=8)

# ======================================================================================= 3. Цели сбора
JOB = 'job=~"$job"'
d3 = Dash("Цели сбора (targets)", "obs-targets", tags=["observability", "targets"],
          variables=[var_query("job", "Job", "label_values(up, job)")],
          description="Все цели скрейпа VictoriaMetrics: кто жив, сколько отдаёт, как долго собирается. Фильтр по job — вверху.")

d3.row("Сводка")
d3.add(stat("Целей UP", f'sum(up{{{JOB}}})', unit="none", decimals=0,
            description="Сколько целей скрейпа отвечает прямо сейчас (с учётом выбранного job).", thresholds=steps(base=GOOD)), w=4, h=4)
d3.add(stat("Целей DOWN", f'count(up{{{JOB}}} == 0) or vector(0)', unit="none", decimals=0, graph=False,
            description="Цели, которые не отдают метрики. Должно быть 0; алерт срабатывает, если цель молчит 10 минут.",
            thresholds=steps((1, CRIT))), w=4, h=4)
d3.add(stat("Job-ов", f'count(count by (job) (up{{{JOB}}}))', unit="none", decimals=0,
            description="Сколько отдельных источников метрик (job) под наблюдением."), w=4, h=4)
d3.add(stat("Сэмплов за цикл", f'sum(scrape_samples_scraped{{{JOB}}})', unit="short", decimals=0,
            description="Сколько точек отдают все цели за один цикл скрейпа (до фильтров). Основной вклад — apiserver, Hubble и Envoy."), w=4, h=4)
d3.add(stat("Самый долгий скрейп", f'max(scrape_duration_seconds{{{JOB}}})', unit="s", decimals=2,
            description="Максимальное время ответа цели. Таймаут скрейпа — 10 с (30 с у Longhorn, Plex, SMART, ZFS). apiserver обычно 1–2 с; "
                        "выше 5 с — нагрузка на control plane.",
            thresholds=steps((5, WARN), (9, CRIT))), w=4, h=4)
d3.add(stat("Ответы целей за цикл", f'sum(scrape_response_size_bytes{{{JOB}}})', unit="bytes", decimals=1,
            description="Сколько байт собирается за цикл со всех целей (в основном apiserver, cAdvisor, Envoy и Hubble)."), w=4, h=4)

d3.row("Состояние по job")
d3.add(state_timeline("Целей UP по job", [(f'min by (job) (up{{{JOB}}})', "{{job}}")],
                      description="Зелёная полоса — все цели job живы, красная — хотя бы одна цель не отвечает; пробел — данных не было "
                                  "(например, пока nas был выключен, мониторинг молчит целиком)."),
       w=24, h=15)

d3.row("Нагрузка сбора")
d3.add(bargauge("Сэмплов за скрейп, топ-10", f'topk(10, sum by (job) (scrape_samples_scraped{{{JOB}}}))', unit="short", decimals=0,
                legend="{{job}}", minv=0,
                description="Кто больше всех отдаёт точек за один цикл. Лидер — apiserver (около 87 тыс., 53 тыс. после фильтра); "
                            "новые тяжёлые источники надо резать фильтрами (metricRelabelConfigs)."), w=8, h=9)
d3.add(bargauge("Время скрейпа, топ-10", f'topk(10, max by (job) (scrape_duration_seconds{{{JOB}}}))', unit="s", decimals=2,
                legend="{{job}}", minv=0, maxv=10, thresholds=steps((5, WARN), (9, CRIT)),
                description="Самые долгие цели по времени ответа. Красный — близко к таймауту 10 с (скрейп будет терять данные)."), w=8, h=9)
d3.add(bargauge("Размер ответа, топ-10", f'topk(10, sum by (job) (scrape_response_size_bytes{{{JOB}}}))', unit="bytes", decimals=1,
                legend="{{job}}", minv=0,
                description="Объём ответа целей по job. apiserver ограничен max_scrape_size=64 МиБ; рост выше 40 МиБ — пора фильтровать гистограммы."),
       w=8, h=9)

d3.row("Динамика")
d3.add(timeseries("Время скрейпа, топ-5 job", [(f'topk(5, max by (job) (scrape_duration_seconds{{{JOB}}}))', "{{job}}")], unit="s", decimals=2,
                  colors=False, legend="table", calcs=["lastNotNull", "max"], fill=6, line=1,
                  description="Как менялось время ответа самых медленных job. Рост apiserver совпадает с нагрузкой на единственный control plane m."),
       w=12, h=9)
d3.add(timeseries("Новые серии за скрейп, топ-5 job", [(f'topk(5, sum by (job) (scrape_series_added{{{JOB}}}))', "{{job}}")], unit="short", decimals=0,
                  colors=False, legend="table", calcs=["lastNotNull", "max"], fill=6, line=1,
                  description="Какие источники порождают новые временные ряды (источник churn). У apiserver они появляются из-за событий и новых объектов; "
                              "постоянно большие значения у одного job — кандидат на фильтр меток."),
       w=12, h=9)

d3.row("Все цели")
d3.add(table("Цели: проблемные сверху",
             [f'max by (job, instance) (up{{{JOB}}})', f'avg by (job, instance) (avg_over_time(up{{{JOB}}}[24h]))',
              f'max by (job, instance) (scrape_duration_seconds{{{JOB}}})', f'max by (job, instance) (scrape_samples_scraped{{{JOB}}})'],
             description="Каждая цель скрейпа: состояние сейчас, доля успешных скрейпов за сутки, время и размер последнего скрейпа. "
                         "Отсортировано по аптайму: цели с проблемами вверху. Аптайм ниже 100% — у подов-однодневок и после перезапусков это нормально.",
             rename={"job": "Job", "instance": "Цель", "Value #A": "Сейчас", "Value #B": "Аптайм 24 ч", "Value #C": "Скрейп", "Value #D": "Сэмплов"},
             sort_by="Аптайм 24 ч", desc=False,
             overrides=[col("Сейчас", {"id": "mappings", "value": up_down_map()}, cell("color-background"),
                            {"id": "unit", "value": "none"}, {"id": "custom.width", "value": 90}),
                        col("Аптайм 24 ч", {"id": "unit", "value": "percentunit"}, {"id": "decimals", "value": 2},
                            {"id": "thresholds", "value": inv_steps((0.95, WARN), (0.99, GOOD))}, cell("color-background"),
                            {"id": "custom.width", "value": 120}),
                        col("Скрейп", {"id": "unit", "value": "s"}, {"id": "decimals", "value": 2},
                            {"id": "thresholds", "value": steps((5, WARN), (9, CRIT))}, cell("color-text"),
                            {"id": "custom.width", "value": 100}),
                        col("Сэмплов", {"id": "unit", "value": "short"}, {"id": "decimals", "value": 0},
                            {"id": "custom.width", "value": 100})]),
       w=24, h=14)

# ======================================================================================= Алерты
RELOADER = ".*-reloader-http"
rules = [
    alert("obs-vm-down", "VictoriaMetrics недоступна",
          f'absent(up{{{VM}}}) or up{{{VM}}} == 0', for_="3m", severity="critical", no_data="OK", err="Alerting",
          summary="VictoriaMetrics не отвечает: метрики не пишутся, алерты слепы",
          description="Хранилище метрик на nas не отдаёт свои метрики, либо Grafana не может выполнить запрос. Пока оно лежит, остальные алерты не работают. "
                      "Что делать: `kubectl -n monitoring get pods -l app.kubernetes.io/name=vmsingle`, `kubectl -n monitoring logs deploy/vmsingle-vm`, "
                      "проверить ноду nas (`kubectl get nodes`) и место на томе."),
    alert("obs-target-down", "Цель сбора не отвечает",
          f'up{{job!~"{RELOADER}"}} == 0', for_="10m", severity="warning",
          summary="Цель {{ $labels.job }} ({{ $labels.instance }}) не отдаёт метрики уже 10+ минут",
          description="VictoriaMetrics не может скрейпить цель: под перезапускается, сервис остановлен, порт закрыт сетевой политикой или нода недоступна. "
                      "Плановые перезагрузки nas/n3 короче 10 минут не доходят до алерта. "
                      "Что делать: дашборд «Цели сбора (targets)» (таблица внизу), `kubectl get pods -A | grep -v Running`, "
                      "`kubectl -n monitoring logs deploy/vmagent-agent -c vmagent | grep -i 'cannot scrape'`."),
    alert("obs-https-key-down", "Ключевой сайт недоступен",
          f'probe_success{{{HTTPS},instance=~"{KEY_SITES}"}} == 0', for_="5m", severity="critical",
          summary="{{ $labels.instance }} недоступен снаружи 5+ минут",
          description="Внешняя проба с n3 не получает допустимый ответ от ключевого сайта (git, реестр, почта, mailadmin, home): от них зависят код, письма и вход во все панели. "
                      "Что делать: дашборд «Доступность сервисов» (лента аптайма), `curl -sIv <адрес>` с любой машины; затем Gateway "
                      "(`kubectl -n kube-system get pods -l k8s-app=cilium-envoy`), под сервиса и нода, на которой он живёт."),
    alert("obs-https-down", "Сайт недоступен",
          f'probe_success{{{HTTPS},instance!~"{KEY_SITES}"}} == 0', for_="5m", severity="warning",
          summary="{{ $labels.instance }} недоступен снаружи 5+ минут",
          description="Внешняя проба с n3 не получает допустимый ответ (200/30x/401/403). Это панели и вспомогательные сервисы (Plex, файлы, Syncthing, ВМки, Longhorn, Hubble, Grafana). "
                      "Что делать: открыть адрес, `kubectl get pods -A | grep -v Running`, проверить Gateway/HTTPRoute и сертификат (`kubectl get certificate -A`)."),
    alert("obs-tls-expiry-warn", "Сертификат скоро истечёт",
          '(((probe_ssl_earliest_cert_expiry{job="probe-https"} > 0) - time()) / 86400 < 14) and '
          '(((probe_ssl_earliest_cert_expiry{job="probe-https"} > 0) - time()) / 86400 >= 5)',
          for_="30m", severity="warning",
          summary="TLS-сертификат {{ $labels.instance }} истекает меньше чем через 14 дней",
          description="cert-manager обязан был продлить его за 30 дней до конца, значит продление застряло (DNS-01/HTTP-01, лимиты Let's Encrypt, ошибка солвера). "
                      "Что делать: `kubectl get certificate -A`, `kubectl describe certificate <имя> -n <ns>`, `kubectl get challenges,orders -A`; "
                      "DNS (DNS-провайдере) правит владелец."),
    alert("obs-tls-expiry-crit", "Сертификат истекает",
          '((probe_ssl_earliest_cert_expiry{job="probe-https"} > 0) - time()) / 86400 < 5',
          for_="30m", severity="critical",
          summary="TLS-сертификат {{ $labels.instance }} истекает меньше чем через 5 дней",
          description="Через несколько дней браузеры и почтовые клиенты перестанут доверять адресу. "
                      "Что делать: срочно `kubectl describe certificate <имя> -n <ns>` и `kubectl get challenges,orders -A`; при необходимости перевыпустить сертификат вручную."),
    alert("obs-tcp-down", "TCP-порт недоступен",
          'probe_success{job=~"probe-tcp|probe-imap",instance!~"mail[.]homelab[.]tv:(143|465|587)|git[.]homelab[.]tv:22"} == 0',
          for_="5m", severity="warning",
          summary="TCP-порт {{ $labels.instance }} недоступен снаружи 5+ минут",
          description="Не открывается порт SFTP (2222), Plex (24400) или Syncthing (22000). Порты почты 143/465/587 и git ssh :22 ведут агенты почты и GitLab. "
                      "Что делать: проверить hostPort и под на nas (`kubectl -n files|plex|syncthing get pods`), правила haproxy на n3 для SFTP, "
                      "NAT/проброс портов на домашнем роутере."),
    alert("obs-vm-disk-30d", "VictoriaMetrics: том заполнится за месяц",
          f'{SECS_LEFT} < {30 * 86400} and {SECS_LEFT} >= {7 * 86400}', for_="1h", severity="warning",
          summary="Том VictoriaMetrics (40 ГиБ) заполнится меньше чем через 30 суток при текущем росте",
          description="Прогноз по тренду за 3 суток. Том nas-local не расширяется: рост означает пересоздание тома. "
                      "Что делать: дашборд «Мониторинг» (размер по типам, churn); уменьшить срок хранения (VM_RETENTION_MONTHS) или отсеять тяжёлые метрики, "
                      "либо заранее пересоздать том большего размера (`vm.yaml.tmpl`, VM_STORAGE_SIZE)."),
    alert("obs-vm-disk-7d", "VictoriaMetrics: том заполнится за неделю",
          f'{SECS_LEFT} < {7 * 86400}', for_="30m", severity="critical",
          summary="Том VictoriaMetrics (40 ГиБ) заполнится меньше чем через 7 суток",
          description="Когда место кончится, хранилище перестанет принимать данные. "
                      "Что делать: срочно сократить срок хранения или пересоздать том большего размера; сверить `vm_data_size_bytes` и причину роста (churn) на дашборде «Мониторинг»."),
    alert("obs-vmagent-queue", "vmagent копит очередь или теряет данные",
          f'(vmagent_remotewrite_pending_data_bytes{{{AGENTS}}} > {64 * 1024 * 1024}) or '
          f'(sum by (job) (increase(vmagent_remotewrite_packets_dropped_total{{{AGENTS}}}[10m])) > 0)',
          for_="10m", severity="warning",
          summary="Сборщик {{ $labels.job }}: очередь отправки в VictoriaMetrics копится или пакеты отбрасываются",
          description="vmagent не успевает отдавать данные в хранилище (оно недоступно, перегружено или медленно пишет на диск). "
                      "Что делать: дашборд «Мониторинг» (ряд «Сбор»), `kubectl -n monitoring logs deploy/vmagent-agent -c vmagent | tail`, "
                      "состояние vmsingle и диска nas."),
    alert("obs-vm-churn", "VictoriaMetrics: высокий churn",
          f'sum(increase(vm_new_timeseries_created_total{{{VM}}}[1h])) > 0.1 * {ACTIVE}', for_="2h", severity="warning",
          summary="Churn VictoriaMetrics: два часа подряд за час создаётся больше 10% от числа активных серий",
          description="Одиночный всплеск после деплоя или перезапуска большого пода (десятки тысяч серий за раз) не считается: нужен устойчивый рост. Постоянно появляются новые временные ряды (метки с uid, имена подов-однодневок, цели с меняющимися адресами). Растут индекс, память и размер тома. "
                      "Что делать: дашборд «Цели сбора» (панель «Новые серии за скрейп»), найти job-источник и отфильтровать метки (metricRelabelConfigs)."),
    alert("obs-stack-restarts", "Компонент мониторинга перезапускался",
          'increase(kube_pod_container_status_restarts_total{exported_namespace=~"monitoring|monitoring-agents",exported_container=~"vmsingle|vmagent|grafana"}[30m]) > 0',
          for_="1m", severity="warning",
          summary="Контейнер {{ $labels.exported_container }} ({{ $labels.exported_pod }}) перезапускался за последние 30 минут",
          description="VictoriaMetrics, vmagent или Grafana упали (OOM или ошибка) и поднялись снова. Операторы vm/grafana сюда не входят: они перезапускаются из-за "
                      "потери аренды лидера регулярно, это видно на дашборде «Мониторинг». "
                      "Что делать: `kubectl -n <ns> describe pod <под>`, `kubectl -n <ns> logs <под> --previous`; при OOM поднять лимит памяти."),
]

HDR = ("Сгенерировано apps/monitoring/dashboards.py — НЕ ПРАВИТЬ РУКАМИ (правьте генератор и запустите: python3 -I apps/monitoring/dashboards.py).\n"
       "Применяет apps/monitoring/dashboards.sh. Папка Grafana: f-observability.")

write_yaml(os.path.join(HERE, "dashboards.yaml"),
           [d1.manifest(NS, FOLDER), d2.manifest(NS, FOLDER), d3.manifest(NS, FOLDER)],
           header=HDR + "\nДашборды: «Доступность сервисов» (obs-availability), «Мониторинг: VictoriaMetrics, vmagent, Grafana» (obs-monitoring), "
                        "«Цели сбора (targets)» (obs-targets).")
write_yaml(os.path.join(HERE, "alerts.yaml"),
           [rule_group_manifest("obs-alerts", NS, FOLDER, rules)],
           header=HDR + "\nПравила: цели сбора, внешние пробы (HTTPS, TCP, срок TLS), место и здоровье VictoriaMetrics/vmagent. "
                        "Если выключена нода nas, VictoriaMetrics и Grafana молчат.")
