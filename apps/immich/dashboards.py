"""Генератор дашборда и алертов Grafana для Immich (photo.example.com): сервер, ML, Valkey, БД, CronJob «входящие».

Запуск: python3 -I apps/immich/dashboards.py  -> dashboards.yaml, alerts.yaml рядом со скриптом.
Источники: kube-state-metrics и cAdvisor (поды ns immich), CNPG (БД immich-db), метрики самого Immich (ServiceMonitor immich-server через IPv4-Service; их мало:
время вызовов репозиториев, память и CPU процессов, число пользователей — ни очередей, ни счётчиков библиотеки Immich не отдаёт),
blackbox-проба https://photo.example.com/api/server/ping (job probe-https; алерт «сайт недоступен» общий — apps/monitoring).
Общие алерты (pod не Ready, CrashLoop, рестарты, Job упал, сайт недоступен, сертификат) уже есть в kube/dashboards и apps/monitoring — здесь только специфичное.
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../monitoring/dashgen"))
from dash import *  # noqa: E402,F401,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "immich", "f-home"
KS = 'exported_namespace="immich"'          # метки kube-state-metrics
CA = 'namespace="immich",container!=""'     # метки cAdvisor
IM = 'job="immich/immich-server"'
DB = 'namespace="immich",pod=~"immich-db-.*"'
PROBE = 'job="probe-https",instance="https://photo.example.com/api/server/ping"'

HEADER = """Дашборд и алерты Immich (папка Grafana f-home). СГЕНЕРИРОВАНО apps/immich/dashboards.py — руками не править.
Применяет apps/monitoring/dashboards.sh. Метрики: kube-state-metrics, cAdvisor, CNPG, Immich (PodMonitor), blackbox."""

d = Dash("Immich — фото", "immich-overview", tags=["home", "immich", "photo"],
         description="Immich на nas (photo.example.com): сервер, машинное обучение на GPU, Valkey, база, CronJob «входящие».")

# ------------------------------------------------------------------ Сводка
d.row("Сводка")


def ready(dep, title, what):
    return stat(title, f'min(kube_deployment_status_replicas_available{{{KS},deployment="{dep}"}})', unit="none",
                thresholds=steps((1, GOOD), base=CRIT), mappings=up_down_map(), color_mode="background", graph=False,
                description=what)


d.add(ready("immich-server", "Сервер", "Есть ли готовая реплика immich-server. DOWN — веб, мобильные приложения и загрузка не работают."), w=4, h=4)
d.add(ready("immich-ml", "ML", "Есть ли готовая реплика immich-ml (распознавание лиц, умный поиск, OCR). DOWN — новые фото обрабатываются без поиска и лиц, очереди копятся."), w=4, h=4)
d.add(ready("valkey", "Valkey", "Очередь заданий Immich. DOWN — фоновые задания стоят. Данных не хранит: после рестарта Immich ставит задания заново."), w=4, h=4)
d.add(stat("БД", f'cnpg_collector_up{{{DB}}}', unit="none", thresholds=steps((1, GOOD), base=CRIT), mappings=up_down_map(),
           color_mode="background", graph=False,
           description="Отвечает ли PostgreSQL immich-db (CNPG). DOWN — Immich не работает совсем."), w=4, h=4)
d.add(stat("Сайт снаружи", f'probe_success{{{PROBE}}}', unit="none", thresholds=steps((1, GOOD), base=CRIT), mappings=up_down_map(),
           color_mode="background", graph=False,
           description="Проба с n3: https://photo.example.com/api/server/ping (цепочка DNS, сертификат, Gateway, сервер)."), w=4, h=4)
d.add(stat("Пользователей", f'max(immich_users_total{{{IM}}})', unit="none", decimals=0, graph=False,
           description="Сколько пользователей в Immich (метрика самого сервера)."), w=4, h=4)

# ------------------------------------------------------------------ Ресурсы
d.row("Ресурсы")
d.add(timeseries("Память контейнеров",
                 [(f'sum by (container)(container_memory_working_set_bytes{{{CA},pod=~"immich-server-.*|immich-ml-.*|valkey-.*"}})', "{{container}}")],
                 unit="bytes", decimals=1, minv=0,
                 description="Рабочая память сервера, ML и Valkey. Лимиты: сервер 16 ГиБ, ML 12 ГиБ, Valkey 0,5 ГиБ. "
                             "При массовой загрузке (миниатюры, видео, OCR) сервер раздувается до ~14 ГиБ — это нормально, приближение к лимиту — риск OOM."),
      w=12, h=8)
d.add(bargauge("Память от лимита",
               f'max by (exported_container)(label_replace(container_memory_working_set_bytes{{{CA},pod=~"immich-server-.*|immich-ml-.*|valkey-.*|immich-db-.*"}}, '
               f'"exported_container", "$1", "container", "(.*)") '
               f'/ on(exported_container) group_left max by (exported_container)(kube_pod_container_resource_limits{{{KS},resource="memory",exported_container=~"server|ml|valkey|postgres"}})) * 100',
               unit="percent", decimals=0, maxv=100, legend="{{exported_container}}",
               thresholds=steps((80, WARN), (92, CRIT)),
               description="Сколько памяти контейнера занято от его лимита. Выше 80% — жёлтый, 92% — красный (дальше OOM-kill и рестарт)."),
      w=12, h=8)
d.add(timeseries("CPU контейнеров",
                 [(f'sum by (container)(rate(container_cpu_usage_seconds_total{{{CA},pod=~"immich-server-.*|immich-ml-.*|valkey-.*|immich-db-.*"}}[$__rate_interval]))', "{{container}}")],
                 unit="short", decimals=2, minv=0,
                 description="Загрузка процессора контейнерами в ядрах (1 = одно ядро). Всплески — миниатюры, видео и ML после больших загрузок. "
                             "Память и CPU делит с Plex и ВМками нода nas."), w=12, h=8)
d.add(timeseries("Память процессов Immich",
                 [(f'sum by (component)(process_memory_usage{{{IM}}})', "{{component}}")],
                 unit="bytes", decimals=1, minv=0,
                 description="Память Node-процессов самого Immich: api — веб и API, jobs — фоновые задания (миниатюры, метаданные). Из метрик Immich."),
      w=12, h=8)

# ------------------------------------------------------------------ Работа сервера
d.row("Работа сервера")
d.add(timeseries("Активность фоновых заданий",
                 [(f'sum(rate(immich_job_repository_get_job_counts_duration_count{{{IM}}}[$__rate_interval]))', "опросы очередей"),
                  (f'sum(rate(immich_asset_repository_get_file_samples_duration_count{{{IM}}}[$__rate_interval]))', "чтение файлов")],
                 unit="ops", decimals=2, minv=0,
                 description="Грубая активность: вызовы репозиториев Immich в секунду. Длины очередей Immich не отдаёт (смотреть Администрирование → Задачи); "
                             "ровная линия на нуле при загрузках — повод заглянуть в логи сервера."), w=12, h=7)
d.add(timeseries("База: размер и соединения",
                 [(f'max(cnpg_pg_database_size_bytes{{{DB},datname="immich"}})', "размер БД immich"),
                  (f'sum(cnpg_backends_total{{{DB}}})', "соединений")],
                 unit="short", decimals=1, minv=0,
                 description="Размер БД Immich (байты, по оси слева — число) и число соединений. БД растёт вместе с библиотекой (метаданные, лица, векторы)."),
      w=12, h=7)

# ------------------------------------------------------------------ Входящие
d.row("Входящие (CronJob immich-inbox)")
d.add(stat("С последней успешной загрузки",
           f'time() - max(kube_cronjob_status_last_successful_time{{{KS},cronjob="immich-inbox"}})', unit="s", decimals=0,
           thresholds=steps((1800, WARN), (7200, CRIT)), graph=False,
           description="Сколько времени прошло с последнего успешного запуска входящих (запуск каждые 10 минут; пустой запуск тоже успех). "
                       "Больше получаса — жёлтый, больше двух часов — красный: CronJob приостановлен, не стартует или падает."), w=6, h=4)
d.add(stat("Упавших Job", f'count(kube_job_status_failed{{{KS},job_name=~"immich-inbox-.*"}} > 0) or vector(0)', unit="none", decimals=0,
           thresholds=steps((1, CRIT)), graph=False,
           description="Сколько упавших запусков висит в истории CronJob. Разобрать (kubectl -n immich logs job/…) и удалить Job, иначе общий алерт будет гореть."),
      w=6, h=4)
d.add(timeseries("Длительность запусков",
                 [(f'max(kube_job_status_completion_time{{{KS},job_name=~"immich-inbox-.*"}}) - max(kube_job_status_start_time{{{KS},job_name=~"immich-inbox-.*"}})', "последний запуск")],
                 unit="s", decimals=0, minv=0,
                 description="Сколько длится запуск. Секунды — файлов нет; минуты и часы — идёт загрузка большой партии. Запуски не накладываются (Forbid)."),
      w=12, h=4)

out = [d.manifest(NS, FOLDER)]
write_yaml(os.path.join(HERE, "dashboards.yaml"), out, header=HEADER)

# ------------------------------------------------------------------ Алерты
rules = [
    alert("immich-mem-high", "Immich: память у лимита",
          f'max by (exported_container)(label_replace(container_memory_working_set_bytes{{{CA},pod=~"immich-server-.*|immich-ml-.*|valkey-.*"}}, '
          f'"exported_container", "$1", "container", "(.*)") '
          f'/ on(exported_container) group_left max by (exported_container)(kube_pod_container_resource_limits{{{KS},resource="memory",exported_container=~"server|ml|valkey"}})) > 0.92',
          for_="15m", severity="warning",
          summary="Immich: контейнер {{ $labels.exported_container }} занял больше 92% лимита памяти",
          description="Скорее всего, массовая обработка (миниатюры, видео, OCR). Если держится долго или были OOM — поднять limits в apps/immich/immich.yaml.tmpl "
                      "(сейчас сервер 16 ГиБ, ML 12 ГиБ; на nas 62 ГиБ, делит с Plex и ВМками) и повторить установщик."),
    alert("immich-oom", "Immich: контейнер убит по памяти (OOM)",
          f'(kube_pod_container_status_last_terminated_reason{{{KS},reason="OOMKilled"}} == 1) '
          f'and on(exported_namespace, exported_pod, exported_container) (increase(kube_pod_container_status_restarts_total{{{KS}}}[30m]) > 0)',
          for_="1m", severity="warning",
          summary="Immich: {{ $labels.exported_container }} убит по памяти (OOM) за последние 30 минут",
          description="Контейнер превысил limits. Посмотреть: kubectl -n immich describe pod <под>; поднять limits в apps/immich/immich.yaml.tmpl. "
                      "Очереди Immich при рестарте ставятся заново, данные не теряются."),
    alert("immich-inbox-stale", "Immich: входящие давно не загружались",
          f'time() - max(kube_cronjob_status_last_successful_time{{{KS},cronjob="immich-inbox"}}) > 7200',
          for_="10m", severity="warning",
          summary="Immich: CronJob входящих не завершался успешно больше 2 часов",
          description="Файлы из /tank/immich/import не уходят в Immich. Проверить: kubectl -n immich get cronjob,job; "
                      "приостановлен ли CronJob (suspend), логи последнего запуска, доступность immich-server. "
                      "Упавший Job после разбора удалить (иначе горит и общий алерт «Job упал»)."),
]
write_yaml(os.path.join(HERE, "alerts.yaml"), [rule_group_manifest("immich-alerts", NS, FOLDER, rules)], header=HEADER)
