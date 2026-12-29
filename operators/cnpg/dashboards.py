#!/usr/bin/env python3
"""Генератор дашбордов и алертов Grafana для PostgreSQL на CloudNativePG (кластеры gitlab-db, stalwart-db, grafana-db) и самого оператора.

Запуск: python3 -I operators/cnpg/dashboards.py  -> dashboards.yaml и alerts.yaml рядом со скриптом.
Метрики: job cnpg-system/cnpg-clusters (PodMonitor `podmonitor.yaml`, порт 9187 каждого инстанса) и cnpg-system/cnpg-cloudnative-pg (оператор).
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../../apps/monitoring/dashgen"))
import dash as _dash  # noqa: E402
from dash import *  # noqa: E402,F401,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "cnpg-system", "f-databases"
HEADER = """Дашборды и алерты PostgreSQL (CloudNativePG) и оператора CNPG для Grafana.
Сгенерировано operators/cnpg/dashboards.py — НЕ ПРАВИТЬ РУКАМИ (правьте генератор и запустите: python3 -I operators/cnpg/dashboards.py).
Применяет apps/monitoring/dashboards.sh."""

CL = 'job="cnpg-system/cnpg-clusters"'
OP = 'job="cnpg-system/cnpg-cloudnative-pg"'
# имя пода CNPG = <кластер>-<номер>; метки exported_cluster есть не у всех метрик, поэтому фильтруем по поду
PODS = 'pod=~"$cluster-[0-9]+"'
SEL = f"{{{CL},{PODS}}}"


def sel(extra=""):
    return f"{{{CL},{PODS}{',' + extra if extra else ''}}}"


def with_targets(panel, items):
    panel["targets"] = _dash._targets(items)
    return panel


# =============================================================== дашборд 1: PostgreSQL
d = Dash("PostgreSQL (CNPG)", "pg-cnpg", tags=["postgres", "databases"], time_from="now-6h",
         description="Кластеры PostgreSQL под управлением CloudNativePG: gitlab-db, stalwart-db, grafana-db.",
         variables=[var_query("cluster", "Кластер", "label_values(cnpg_collector_up, exported_cluster)")])

d.row("Сводка")
d.add(stat("Состояние", f"min(up{sel()}) * min(cnpg_collector_up{sel()})", unit="none",
           description="UP — все выбранные инстансы отвечают на скрейп и подключение экспортёра к PostgreSQL работает. DOWN — "
                       "инстанс недоступен или БД не принимает подключения: смотри `kubectl -n <ns> get pod,cluster`.",
           thresholds=steps((1, GOOD), base=CRIT), mappings=up_down_map("UP", "DOWN"), graph=False, color_mode="background",
           instant=True), w=4, h=4)
d.add(with_targets(stat("Primary / реплики", "x", unit="none", graph=False, color_mode="value",
                        description="Сколько инстансов сейчас primary (запись) и сколько реплик (только чтение). Сейчас у всех трёх кластеров "
                                    "по одному инстансу, реплик нет — отказоустойчивости нет, при потере диска/ноды данные только из бэкапа."),
                   [(f"count(cnpg_pg_replication_in_recovery{sel()} == 0) or vector(0)", "Primary", {"instant": True}),
                    (f"count(cnpg_pg_replication_in_recovery{sel()} == 1) or vector(0)", "Реплики", {"instant": True})]),
      w=4, h=4)
p = with_targets(stat("Версия PostgreSQL", "x", unit="none", graph=False,
                      description="Мажорная.минорная версия PostgreSQL у выбранных кластеров. Разные версии в одном списке — идёт обновление образа."),
                 [(f"max by (full) (cnpg_collector_postgres_version{sel()})", "{{full}}", {"instant": True})])
p["options"]["textMode"] = "name"
d.add(p, w=4, h=4)
d.add(stat("Аптайм (минимум)", f"min(time() - cnpg_pg_postmaster_start_time{sel()})", unit="s", decimals=1, graph=False,
           description="Время с последнего старта postmaster у самого «свежего» инстанса. Красный — перезапуск только что (<5 мин), "
                       "жёлтый — менее часа назад. Частые перезапуски — смотри события пода и память.",
           thresholds=inv_steps((300, WARN), (3600, GOOD)), instant=True), w=4, h=4)
d.add(stat("Соединения, % от max",
           f"max(sum by (pod) (cnpg_backends_total{sel()}) / on (pod) cnpg_pg_settings_setting{sel('name=\"max_connections\"')})",
           unit="percentunit", decimals=1,
           description="Максимальная заполненность лимита max_connections среди выбранных инстансов. Жёлтый от 70%, красный от 80% "
                       "(алерт). Упёрлись в лимит — приложения получат «too many clients»: ищи утечки соединений или подними лимит.",
           thresholds=steps((0.7, WARN), (0.8, CRIT)), instant=True), w=4, h=4)
d.add(stat("Deadlocks за 24 ч", f"sum(increase(cnpg_pg_stat_database_deadlocks{sel('datname=~\".+\"')}[24h]))", unit="none",
           decimals=0, graph=False,
           description="Взаимные блокировки транзакций, разрешённые PostgreSQL откатом одной из них. В здоровой системе 0; "
                       "повторяющиеся — баг в приложении (порядок блокировок).",
           thresholds=steps((1, WARN), (10, CRIT)), instant=True), w=4, h=4)

d.row("Нагрузка")
d.add(timeseries("Транзакции в секунду",
                 [(f"sum(rate(cnpg_pg_stat_database_xact_commit{sel()}[$__rate_interval]))", "коммиты"),
                  (f"sum(rate(cnpg_pg_stat_database_xact_rollback{sel()}[$__rate_interval]))", "откаты")],
                 unit="ops", decimals=1, legend="table",
                 description="Коммиты и откаты транзакций по выбранным кластерам. Доля откатов заметно выше обычной — приложение "
                             "ловит ошибки (конфликты, дедлоки, нарушения ограничений)."), w=8, h=8)
d.add(timeseries("Соединения по состояниям",
                 [(f"sum by (state) (cnpg_backends_total{sel()})", "{{state}}")],
                 unit="short", decimals=0, stack=True, colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Подключения к PostgreSQL: active — выполняют запрос, idle — простаивают в пуле приложения, "
                             "idle in transaction — открыли транзакцию и молчат (держат блокировки и мешают vacuum)."), w=8, h=8)
d.add(timeseries("Cache hit ratio",
                 [(f"sum by (pod) (rate(cnpg_pg_stat_database_blks_hit{sel()}[$__rate_interval])) / "
                   f"(sum by (pod) (rate(cnpg_pg_stat_database_blks_hit{sel()}[$__rate_interval])) + "
                   f"sum by (pod) (rate(cnpg_pg_stat_database_blks_read{sel()}[$__rate_interval])))", "{{pod}}")],
                 unit="percentunit", decimals=2, colors=False, maxv=1, legend="table", calcs=["lastNotNull", "min"],
                 description="Доля чтений блоков из кэша PostgreSQL (shared_buffers) вместо диска. Для OLTP-нагрузки норма >99%; "
                             "устойчиво ниже 95% — не хватает shared_buffers/памяти или идут полные сканирования таблиц."), w=8, h=8)

d.row("Блокировки и ожидания")
d.add(timeseries("Ожидают блокировку",
                 [(f"sum by (pod) (cnpg_backends_waiting_total{sel()})", "{{pod}}")],
                 unit="short", decimals=0, colors=False, legend="list", thresholds=steps((1, WARN)),
                 description="Сколько соединений прямо сейчас ждут тяжёлую блокировку (lock). Короткие всплески нормальны; "
                             "если ожидание держится 15 минут и дольше — алерт: найти блокирующий запрос в pg_stat_activity/pg_locks."),
      w=12, h=7)
d.add(timeseries("Самая долгая транзакция",
                 [(f"max by (pod) (cnpg_backends_max_tx_duration_seconds{sel()})", "{{pod}}")],
                 unit="s", decimals=0, colors=False, legend="list",
                 description="Возраст самой старой открытой транзакции. Часами висящая транзакция (особенно idle in transaction) "
                             "блокирует autovacuum и раздувает таблицы."), w=12, h=7)

d.row("Данные и возраст транзакций")
d.add(bargauge("Размеры баз", f"cnpg_pg_database_size_bytes{sel('datname!~\"template.*|postgres\"')}", unit="bytes",
               legend="{{pod}} · {{datname}}", minv=0, decimals=1,
               description="Размер пользовательских баз данных (без служебных postgres/template). Рост — на дашборде "
                           "хранилища (PVC на Longhorn/local-path)."), w=12, h=7)
d.add(timeseries("Возраст xid / multixact",
                 [(f"max(cnpg_pg_database_xid_age{sel()})", "xid (макс.)"),
                  (f"max(cnpg_pg_database_mxid_age{sel()})", "multixact (макс.)")],
                 unit="short", decimals=0, legend="table", calcs=["lastNotNull", "max"],
                 description="Возраст самой старой необработанной транзакции. Autovacuum «замораживает» строки при 200 млн (xid) / 400 млн "
                             "(multixact). Предел wraparound ~2,1 млрд: при приближении PostgreSQL остановит запись. "
                             "Алерты: warning от 1 млрд, critical от 1,8 млрд."), w=12, h=7)

d.row("WAL, контрольные точки, фоновая запись")
d.add(timeseries("Генерация WAL",
                 [(f"sum by (pod) (rate(cnpg_collector_wal_bytes{sel()}[$__rate_interval]))", "{{pod}}")],
                 unit="Bps", decimals=1, colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Скорость записи журнала WAL. Пики — массовые изменения/импорты; постоянно высокий уровень — много записи на диск."),
      w=6, h=8)
d.add(timeseries("WAL на диске",
                 [(f"cnpg_collector_pg_wal{sel('value=\"size\"')}", "{{pod}}")],
                 unit="bytes", decimals=1, colors=False, legend="list",
                 description="Размер каталога pg_wal. Без архивации растёт до max_wal_size (1 ГБ) и держится около него; "
                             "выход заметно выше — зависшая репликация/слот или невыполняемые контрольные точки."), w=6, h=8)
d.add(timeseries("Контрольные точки в минуту",
                 [(f"sum(rate(cnpg_pg_stat_checkpointer_checkpoints_timed{sel()}[$__rate_interval])) * 60", "по таймеру"),
                  (f"sum(rate(cnpg_pg_stat_checkpointer_checkpoints_req{sel()}[$__rate_interval])) * 60", "по требованию")],
                 unit="short", decimals=2, legend="table",
                 description="Checkpoint по таймеру (раз в 5 мин на инстанс) — норма. Частые «по требованию» значат, что WAL быстро "
                             "заполняет max_wal_size: стоит увеличить max_wal_size."), w=6, h=8)
d.add(timeseries("Запись буферов на диск",
                 [(f"sum(rate(cnpg_pg_stat_checkpointer_buffers_written{sel()}[$__rate_interval])) * 8192", "checkpointer"),
                  (f"sum(rate(cnpg_pg_stat_bgwriter_buffers_clean{sel()}[$__rate_interval])) * 8192", "bgwriter")],
                 unit="Bps", decimals=1, legend="table",
                 description="Сколько грязных страниц сбрасывают на диск checkpointer и фоновый писатель (bgwriter). "
                             "Нагрузка на диск от самой БД; высокая при постоянных обновлениях."), w=6, h=8)


# =============================================================== дашборд 2: оператор
o = Dash("CNPG: оператор", "pg-operator", tags=["postgres", "databases", "operator"], time_from="now-24h",
         description="Оператор CloudNativePG: состояние, лидерство (lease), перезапуски, reconcile и обращения к API Kubernetes.")

o.row("Сводка")
o.add(stat("Оператор", f"max(up{{{OP}}}) or vector(0)", unit="none", graph=False, color_mode="background", instant=True,
           thresholds=steps((1, GOOD), base=CRIT), mappings=up_down_map("UP", "DOWN"),
           description="UP — оператор отвечает на скрейп метрик. DOWN — управляющий под не работает: кластеры PostgreSQL продолжают "
                       "работать, но не чинятся и не обновляются, пока оператор не вернётся."), w=4, h=4)
o.add(stat("Лидер (lease)", f"max(leader_election_master_status{{{OP}}}) or vector(0)", unit="none", graph=False,
           color_mode="background", instant=True, thresholds=steps((1, GOOD), base=CRIT),
           mappings=up_down_map("ЛИДЕР", "НЕТ"),
           description="Держит ли оператор lease лидерства. «НЕТ» — оператор не владеет lease и не управляет кластерами "
                       "(кратко при старте — норма)."), w=4, h=4)
o.add(stat("Кластеров под управлением", "count(count by (exported_cluster) (cnpg_collector_up))", unit="none", decimals=0,
           graph=False, instant=True,
           description="Число кластеров PostgreSQL, отдающих метрики (по меткам экспортёра инстансов): сейчас gitlab-db, stalwart-db, grafana-db."),
      w=4, h=4)
o.add(stat("Аптайм оператора", f"time() - max(process_start_time_seconds{{{OP}}})", unit="s", decimals=1, graph=False,
           instant=True, thresholds=inv_steps((900, WARN), (7200, GOOD)),
           description="Время с последнего старта процесса оператора. Красный — менее 15 минут, жёлтый — менее 2 часов: "
                       "оператор недавно перезапускался (известная проблема: теряет lease и завершается)."), w=4, h=4)
o.add(stat("Перезапуски за 24 ч", f"sum(changes(process_start_time_seconds{{{OP}}}[24h]))", unit="none", decimals=0,
           graph=False, instant=True, thresholds=steps((1, WARN), (6, CRIT)),
           description="Сколько раз процесс оператора стартовал заново за сутки. Должно быть 0. Сейчас оператор регулярно "
                       "завершается с «leader election lost» (код 1): таймаут обновления lease из-за задержек API/нагрузки на m."),
      w=4, h=4)
o.add(stat("Ошибки reconcile за 24 ч",
           f"sum(increase(controller_runtime_reconcile_errors_total{{{OP}}}[24h]))", unit="none", decimals=0, graph=False,
           instant=True, thresholds=steps((1, WARN), (20, CRIT)),
           description="Неудачные циклы согласования кластеров/бэкапов/пулеров. Единичные при перезапусках допустимы, "
                       "устойчивый рост — смотри `kubectl -n cnpg-system logs deploy/cnpg-cloudnative-pg`."), w=4, h=4)

o.row("Перезапуски и лидерство")
o.add(timeseries("Аптайм процесса оператора",
                 [(f"time() - process_start_time_seconds{{{OP}}}", "{{pod}}")],
                 unit="s", decimals=1, colors=False, legend="hidden", fill=10,
                 description="«Пила»: каждый обрыв вниз до нуля — перезапуск оператора. Чем реже зубцы, тем стабильнее."), w=12, h=8)
o.add(timeseries("Перезапуски за скользящий час",
                 [(f"sum(changes(process_start_time_seconds{{{OP}}}[1h]))", "перезапуски")],
                 unit="short", decimals=0, legend="hidden", drawstyle="bars", fill=60,
                 description="Сколько стартов процесса оператора произошло за последний час (скользящее окно)."), w=12, h=8)
o.add(state_timeline("Лидерство (lease)",
                     [(f"max(leader_election_master_status{{{OP}}})", "лидер")],
                     mappings=[{"type": "value", "options": {"0": {"text": "НЕТ", "color": CRIT, "index": 0},
                                                             "1": {"text": "ЛИДЕР", "color": GOOD, "index": 1}}}],
                     description="Зелёное — оператор держит lease. Разрывы (нет данных) — оператор не работал (рестарт); красное — "
                                 "процесс жив, но lease потерян."), w=24, h=4)

o.row("Согласование (reconcile)")
o.add(timeseries("Reconcile в минуту по результату",
                 [(f"sum by (result) (rate(controller_runtime_reconcile_total{{{OP}}}[$__rate_interval])) * 60", "{{result}}")],
                 unit="short", decimals=2, colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Циклы согласования по результату: success, requeue_after (ждёт), requeue, error. "
                             "Оператор срабатывает на события, поэтому в тишине около нуля; error — проблема."), w=8, h=8)
o.add(timeseries("Ошибки reconcile по контроллерам",
                 [(f"sum by (controller) (rate(controller_runtime_reconcile_errors_total{{{OP}}}[$__rate_interval])) * 60", "{{controller}}")],
                 unit="short", decimals=2, colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Ошибки в минуту по контроллерам (cluster, backup, pooler, plugin, database-role...). Должны быть нулевыми."),
      w=8, h=8)
o.add(timeseries("Очередь и повторы",
                 [(f"sum(workqueue_depth{{{OP}}})", "глубина очереди"),
                  (f"sum(rate(workqueue_retries_total{{{OP}}}[$__rate_interval])) * 60", "повторы в минуту")],
                 unit="short", decimals=2, legend="table",
                 description="Очередь задач на согласование и повторные попытки. Постоянно ненулевая очередь — оператор не успевает или упирается в ошибки."),
      w=8, h=8)

o.row("Ресурсы и API Kubernetes")
o.add(timeseries("Память оператора",
                 [(f"process_resident_memory_bytes{{{OP}}}", "память (RSS)")],
                 unit="bytes", decimals=1, legend="hidden",
                 description="Резидентная память процесса оператора (обычно 60-120 МБ). Рост без насыщения — утечка; упор в лимит — OOM."),
      w=8, h=7)
o.add(timeseries("CPU оператора",
                 [(f"rate(process_cpu_seconds_total{{{OP}}}[$__rate_interval])", "ядра")],
                 unit="short", decimals=3, legend="hidden",
                 description="Потребление CPU процессом (ядер). Оператор в покое почти не использует CPU."), w=8, h=7)
o.add(timeseries("Обращения к API Kubernetes",
                 [(f"sum by (code) (rate(rest_client_requests_total{{{OP}}}[$__rate_interval])) * 60", "код {{code}}")],
                 unit="short", decimals=1, colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Запросы оператора к apiserver в минуту по коду ответа. «<error>» — запрос не дошёл (таймаут/обрыв): "
                             "именно такие сбои при обновлении lease приводят к потере лидерства. 409 — конфликты версий, единичные нормальны."),
      w=8, h=7)

# =============================================================== алерты
rules = [
    alert("pg-instance-down", "PostgreSQL: инстанс недоступен",
          f'min by (pod, namespace) (up{{{CL}}}) == 0 or min by (pod, namespace) (cnpg_collector_up{{{CL}}}) == 0',
          for_="3m", severity="critical",
          summary="PostgreSQL {{ $labels.pod }} ({{ $labels.namespace }}) недоступен",
          description="Метрики инстанса не снимаются или экспортёр не может подключиться к PostgreSQL. Приложения, которые используют эту БД, "
                      "скорее всего не работают (gitlab-db - GitLab, stalwart-db - почта, grafana-db - Grafana). "
                      "Что делать: `kubectl -n {{ $labels.namespace }} get cluster,pod`, `kubectl -n {{ $labels.namespace }} describe pod {{ $labels.pod }}`, "
                      "логи `kubectl -n {{ $labels.namespace }} logs {{ $labels.pod }} -c postgres`; проверить PVC и ноду пода."),
    alert("pg-cluster-vanished", "PostgreSQL: кластер перестал отдавать метрики",
          'count by (exported_cluster) (max_over_time(cnpg_collector_up[2h])) unless count by (exported_cluster) (cnpg_collector_up)',
          for_="5m", severity="critical",
          summary="Кластер PostgreSQL {{ $labels.exported_cluster }} пропал из метрик (был в последние 2 часа)",
          description="Все поды кластера исчезли (под удалён, нода выключена или не стартует) или перестали скрейпиться. "
                      "Что делать: `kubectl get cluster -A`, `kubectl get pod -A | grep {{ $labels.exported_cluster }}`, статус нод. "
                      "Если кластер удалён намеренно, алерт погаснет через 2 часа."),
    alert("pg-connections-high", "PostgreSQL: соединения близки к max_connections",
          f'sum by (pod) (cnpg_backends_total{{{CL}}}) / on (pod) cnpg_pg_settings_setting{{{CL},name="max_connections"}} > 0.8',
          for_="5m", severity="warning",
          summary="PostgreSQL {{ $labels.pod }}: занято больше 80% соединений",
          description="Приложения скоро получат «too many clients already». Что делать: посмотреть, кто держит соединения "
                      "(`kubectl -n <ns> exec <pod> -c postgres -- psql -c 'select usename, state, count(*) from pg_stat_activity group by 1,2'`), "
                      "найти утечку в приложении или поднять max_connections в Cluster (`spec.postgresql.parameters`)."),
    alert("pg-xid-age-warning", "PostgreSQL: возраст xid/multixact растёт",
          f'((max by (pod) (cnpg_pg_database_xid_age{{{CL}}}) > 1e9) or (max by (pod) (cnpg_pg_database_mxid_age{{{CL}}}) > 1e9)) <= 1.8e9',
          for_="30m", severity="warning",
          summary="PostgreSQL {{ $labels.pod }}: возраст транзакций превысил 1 млрд (предел wraparound ~2,1 млрд)",
          description="Autovacuum не успевает замораживать строки (обычно держат долгие транзакции, неактивные слоты репликации или "
                      "отключённый autovacuum). Что делать: найти старые транзакции в pg_stat_activity (xact_start), закрыть зависшие, "
                      "проверить `select datname, age(datfrozenxid) from pg_database`, при необходимости выполнить `VACUUM (FREEZE)` вручную."),
    alert("pg-xid-age-critical", "PostgreSQL: возраст xid/multixact близок к wraparound",
          f'(max by (pod) (cnpg_pg_database_xid_age{{{CL}}}) > 1.8e9) or (max by (pod) (cnpg_pg_database_mxid_age{{{CL}}}) > 1.8e9)',
          for_="10m", severity="critical",
          summary="PostgreSQL {{ $labels.pod }}: возраст транзакций выше 1,8 млрд, близок предел 2,1 млрд",
          description="Вблизи предела PostgreSQL перейдёт в режим только-чтение и остановит запись, чтобы избежать порчи данных. "
                      "Срочно: найти и завершить долгие транзакции, выполнить `VACUUM (FREEZE)` по самой старой базе (datfrozenxid)."),
    alert("pg-replication-lag", "PostgreSQL: отставание реплики или остановка приёма WAL",
          f'max by (pod, namespace) (cnpg_pg_replication_lag{{{CL}}} > 300 and on (pod) cnpg_pg_replication_in_recovery{{{CL}}} == 1) or '
          f'max by (pod, namespace) (cnpg_pg_replication_is_wal_receiver_up{{{CL}}} == 0 and on (pod) cnpg_pg_replication_in_recovery{{{CL}}} == 1)',
          for_="10m", severity="warning",
          summary="PostgreSQL: реплика {{ $labels.pod }} отстаёт от primary или не принимает WAL",
          description="Реплика не успевает применять изменения или потеряла связь с primary. Сейчас реплик в кластере нет, правило "
                      "сработает только после их добавления. Что делать: `kubectl -n {{ $labels.namespace }} get cluster`, "
                      "логи реплики и primary, нагрузка на диск и сеть."),
    alert("pg-lock-waits", "PostgreSQL: соединения устойчиво ждут блокировку",
          f'cnpg_backends_waiting_total{{{CL}}} > 0',
          for_="15m", severity="warning",
          summary="PostgreSQL {{ $labels.pod }}: 15 минут есть соединения, ожидающие блокировку",
          description="Какая-то транзакция держит блокировку, остальные в очереди (приложение может подвисать). Что делать: "
                      "`kubectl -n {{ $labels.namespace }} exec {{ $labels.pod }} -c postgres -- psql -c "
                      "\"select pid, state, wait_event_type, now()-xact_start as age, left(query,80) from pg_stat_activity where wait_event_type='Lock'\"`; "
                      "найти блокирующий pid через pg_blocking_pids() и завершить зависшую сессию (pg_terminate_backend)."),
    alert("pg-deadlocks", "PostgreSQL: повторяющиеся deadlock",
          f'sum by (pod, namespace) (increase(cnpg_pg_stat_database_deadlocks{{{CL},datname=~".+"}}[1h])) > 3',
          for_="5m", severity="warning",
          summary="PostgreSQL {{ $labels.pod }}: больше 3 deadlock за час",
          description="Транзакции взаимно блокируют друг друга, PostgreSQL откатывает одну из них. Разовые deadlock допустимы, "
                      "повторяющиеся — проблема в приложении (порядок блокировок). Что делать: смотреть логи PostgreSQL по запросу "
                      "'deadlock detected' и определить приложение/запрос."),
    alert("pg-operator-down", "CNPG: оператор недоступен",
          f'absent(up{{{OP}}} == 1)',
          for_="10m", severity="critical",
          summary="Оператор CloudNativePG недоступен более 10 минут",
          description="Кластеры PostgreSQL продолжают работать, но без оператора не будет самолечения (failover, пересоздание подов, обновления). "
                      "Что делать: `kubectl -n cnpg-system get pod,deploy`, `kubectl -n cnpg-system logs deploy/cnpg-cloudnative-pg --previous`; "
                      "частые рестарты из-за «leader election lost» — нагрузка на control plane (нода m)."),
]

write_yaml(os.path.join(HERE, "dashboards.yaml"),
           [d.manifest(namespace=NS, folder=FOLDER), o.manifest(namespace=NS, folder=FOLDER)], header=HEADER)
write_yaml(os.path.join(HERE, "alerts.yaml"),
           [rule_group_manifest("cnpg-postgres", NS, FOLDER, rules)], header=HEADER)
