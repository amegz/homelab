#!/usr/bin/env python3
"""Генератор дашбордов и алертов Grafana для GitLab (нода n3). Пишет dashboards.yaml и alerts.yaml рядом.
Запуск: python3 -I apps/git/dashboards.py   (правила оформления — apps/monitoring/dashgen/README.md)

Метрики GitLab собирает apps/git/podmonitor.yaml (с 04.11): puma/sidekiq (job gitlab-metrics-v4, метка component), gitaly, workhorse,
redis (redis_exporter), registry (job gitlab/gitlab). Встроенные Prometheus/gitlab-exporter/node-exporter Omnibus ВЫКЛЮЧЕНЫ (память n3
тесная), поэтому нет метрик «размер очереди Sidekiq» (sidekiq_queue_size) и postgres-метрик самого GitLab — очередь оценивается по
задержке старта задач и разнице «поставлено - выполнено»; PostgreSQL берётся из CloudNativePG (gitlab-db).
Дашборды: «GitLab: обзор» (git-overview), «GitLab: Rails и Sidekiq» (git-rails), «GitLab: Gitaly, Workhorse, Redis, Registry» (git-services).
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../monitoring/dashgen"))
from dash import *  # noqa: E402,F401,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS = "gitlab"
FOLDER = "f-git"
GL_POD = 'exported_pod=~"gitlab-[a-z0-9]{8,10}-[a-z0-9]{5}"'      # Deployment gitlab (не gitlab-db-N)
# node-exporter отдаёт instance по IP; 203.0.113.20 — нода n3 (kube_node_info{node="n3"}).
N3 = 'instance="203.0.113.20:9100"'
SSH = 'instance="git.example.com:22"'
WEB = 'instance=~"https://(git|registry)[.]homelab[.]tv/.*"'
PROBES = f'{{job=~"probe-https|probe-tcp",instance=~"git[.]homelab[.]tv:22|https://(git|registry)[.]homelab[.]tv/.*"}}'

# ---- общие выражения по метрикам GitLab (component ставит PodMonitor/ServiceMonitor)
COMPS = "puma|sidekiq|gitaly|workhorse|redis|registry"
APDEX = ('sum(increase(gitlab_sli_rails_request_apdex_success_total[1h])) / sum(increase(gitlab_sli_rails_request_apdex_total[1h]))')
WH_5XX = ('100 * sum(increase(gitlab_workhorse_http_requests_total{code=~"5.."}[15m])) / sum(increase(gitlab_workhorse_http_requests_total[15m]))')
SK_WAIT = ('sum(rate(sidekiq_jobs_queue_duration_seconds_sum[15m])) / sum(rate(sidekiq_jobs_queue_duration_seconds_count[15m]))')
SK_FAIL_1H = 'sum(increase(sidekiq_jobs_completion_seconds_count{job_status="fail"}[1h]))'
GITALY_BAD = 'Internal|Unavailable|DataLoss|DeadlineExceeded|Unknown|ResourceExhausted'
GITALY_ERR_1H = f'sum(increase(grpc_server_handled_total{{component="gitaly",grpc_code=~"{GITALY_BAD}"}}[1h]))'

d = Dash("GitLab: обзор", "git-overview", tags=["git", "gitlab"],
         description="GitLab на ноде n3: доступность снаружи, ключевые показатели приложения, ресурсы подов gitlab и gitlab-db, тома, нода n3. "
                     "Подробности — на дашбордах «GitLab: Rails и Sidekiq» и «GitLab: Gitaly, Workhorse, Redis, Registry».")

d.row("Сводка")
d.add(stat("Веб GitLab", f'probe_success{{instance="https://git.example.com/users/sign_in"}}', unit="none", mappings=up_down_map(),
           thresholds=steps((1, GOOD), base=CRIT), color_mode="background", graph=False, text_size=28,
           description="Проба HTTPS страницы входа https://git.example.com/users/sign_in с n3. DOWN — веб и git по HTTPS недоступны."), w=4, h=4)
d.add(stat("Container Registry", 'probe_success{instance="https://registry.example.com/v2/"}', unit="none", mappings=up_down_map(),
           thresholds=steps((1, GOOD), base=CRIT), color_mode="background", graph=False, text_size=28,
           description="Проба https://registry.example.com/v2/ (ответ 401 — норма: реестр жив, нужна авторизация)."), w=4, h=4)
d.add(stat("Git по SSH (:22)", f'probe_success{{{SSH}}}', unit="none", mappings=up_down_map(), thresholds=steps((1, GOOD), base=CRIT),
           color_mode="background", graph=False, text_size=28,
           description="TCP-проба git.example.com:22 (git clone/push по SSH). DOWN — haproxy/hostPort на n3 или GitLab Shell лежат."), w=4, h=4)
d.add(stat("Под GitLab", f'max(kube_pod_status_ready{{exported_namespace="gitlab",condition="true",{GL_POD}}})', unit="none",
           mappings=up_down_map("Ready", "НЕ Ready"), thresholds=steps((1, GOOD), base=CRIT), color_mode="background", graph=False,
           text_size=24, description="Готовность пода gitlab (omnibus: Puma, Sidekiq, Gitaly, Redis, Workhorse внутри одного контейнера). "
                                     "Долго «НЕ Ready» — идёт запуск (он длится несколько минут) или GitLab упал."), w=4, h=4)
d.add(stat("Перезапуски (24 ч)", 'sum(increase(kube_pod_container_status_restarts_total{exported_namespace="gitlab"}[24h]))',
           unit="short", decimals=0, thresholds=steps((1, WARN), (3, CRIT)), graph=False,
           description="Сколько раз перезапускались контейнеры gitlab и gitlab-db за сутки. 1 — после планового обновления/перезагрузки n3, "
                       "больше — падения (OOM): смотреть `kubectl -n gitlab describe pod`."), w=4, h=4)
d.add(stat("Память GitLab от лимита", '100 * container_memory_working_set_bytes{namespace="gitlab",container="gitlab"} '
                                      '/ container_spec_memory_limit_bytes{namespace="gitlab",container="gitlab"}',
           unit="percent", decimals=0, thresholds=steps((80, WARN), (92, CRIT)), graph=True,
           description="Рабочий набор памяти gitlab к лимиту пода (4,5 ГиБ). За неделю доходило до 93% — это OOM-риск: при превышении "
                       "лимита контейнер убивается. Выше 92% устойчиво — снижать число воркеров Puma/Sidekiq или поднять лимит."), w=4, h=4)

d.row("Приложение (метрики GitLab)")
d.add(stat("Apdex Rails (1 ч)", APDEX, unit="percentunit", decimals=1, thresholds=inv_steps((0.8, WARN), (0.95, GOOD)), graph=False,
           description="Доля запросов Rails, уложившихся в целевое время (SLI apdex GitLab) за час. Ниже 95% — GitLab отвечает медленно, "
                       "ниже 80% — пользователи это замечают. Нет данных при отсутствии запросов."), w=6, h=4)
d.add(stat("5xx Workhorse (15 мин)", WH_5XX, unit="percent", decimals=1, thresholds=steps((2, WARN), (5, CRIT)), graph=False,
           description="Доля ответов 5xx (502 — Rails недоступен) на входе GitLab за 15 минут. Единичные 502 бывают при перезапуске; "
                       "устойчиво выше 5% — Rails/Puma не справляются или упали."), w=6, h=4)
d.add(stat("Ожидание задач Sidekiq", SK_WAIT, unit="s", decimals=2, thresholds=steps((10, WARN), (30, CRIT)), graph=False,
           description="Среднее время от постановки задачи в очередь до старта за 15 минут. В норме доли секунды; десятки секунд — "
                       "Sidekiq не успевает (всего 5 потоков)."), w=6, h=4)
d.add(stat("Ошибки Gitaly (1 ч)", GITALY_ERR_1H, unit="short", decimals=0, thresholds=steps((1, WARN), (10, CRIT)), graph=False,
           description="Серьёзные ошибки RPC Gitaly (Internal, Unavailable, DataLoss, DeadlineExceeded и т.п.) за час. В норме 0 — "
                       "иначе проблема с хранилищем репозиториев."), w=6, h=4)

d.row("Доступность снаружи")
d.add(state_timeline("Пробы GitLab", [(f'probe_success{PROBES}', "{{instance}}")],
                     description="Blackbox с n3: HTTPS git и registry, SSH :22. Красное — проба не прошла. Отказ только SSH при живом вебе — "
                                 "смотреть haproxy на n3 и gitlab-shell; провал всех трёх — упал сам GitLab или нода."), w=12, h=7)
d.add(timeseries("Время ответа проб", [(f'probe_duration_seconds{PROBES}', "{{instance}}")], unit="s", decimals=3, colors=False,
                 legend="table", calcs=["lastNotNull", "max"], fill=8,
                 description="Время выполнения проб. HTTPS страницы входа — 0.1–0.3 с; SSH — миллисекунды. Устойчивые секунды — "
                             "перегрузка GitLab (Puma) или канала."), w=12, h=7)

d.row("Поды GitLab и PostgreSQL")
d.add(timeseries("CPU (ядер)", [
    ('sum(rate(container_cpu_usage_seconds_total{namespace="gitlab",container="gitlab"}[$__rate_interval]))', "GitLab"),
    ('sum(rate(container_cpu_usage_seconds_total{namespace="gitlab",container="postgres"}[$__rate_interval]))', "PostgreSQL (gitlab-db)")],
    unit="short", decimals=2,
    description="Потребление CPU в ядрах. GitLab в покое 0.1–0.3, при CI/индексации и обновлении — до нескольких ядер; "
                "запрос пода 1 ядро, на ноде n3 всего 4 ядра."), w=8, h=7)
d.add(timeseries("Память (рабочий набор)", [
    ('sum(container_memory_working_set_bytes{namespace="gitlab",container="gitlab"})', "GitLab"),
    ('sum(container_memory_working_set_bytes{namespace="gitlab",container="postgres"})', "PostgreSQL (gitlab-db)"),
    ('sum(container_spec_memory_limit_bytes{namespace="gitlab",container="gitlab"})', "лимит GitLab")],
    unit="bytes", decimals=1,
    description="Рабочий набор памяти и лимит контейнера gitlab (4,5 ГиБ, верхняя линия). Приближение к лимиту — риск OOM. "
                "У PostgreSQL лимит 1,5 ГиБ."), w=8, h=7)
d.add(bargauge("Заполнение томов (PVC)", '100 * kubelet_volume_stats_used_bytes{namespace="gitlab"} '
                                          '/ kubelet_volume_stats_capacity_bytes{namespace="gitlab"}',
               unit="percent", legend="{{persistentvolumeclaim}}", thresholds=steps((70, WARN), (85, CRIT)), minv=0, maxv=100, decimals=0,
               description="Заполнение томов Longhorn: gitlab-data (60 ГиБ, репозитории, реестр, загрузки), gitlab-db-2 (10 ГиБ), "
                           "gitlab-logs, gitlab-config. Свыше 85% — расширять том или чистить; общий алерт на PVC ведёт агент мониторинга."), w=8, h=7)

d.row("PostgreSQL (gitlab-db)")
d.add(timeseries("Соединения с БД", [('sum by (state)(cnpg_backends_total{namespace="gitlab",datname="gitlabhq_production"})', "{{state}}")],
                 unit="short", decimals=0, colors=False,
                 description="Подключения к gitlabhq_production по состояниям: idle — пул Puma и Sidekiq (около 15), active — запросы. "
                             "Десятки активных или рост idle — БД не справляется."), w=12, h=7)
d.add(timeseries("Транзакции в секунду", [
    ('sum(rate(cnpg_pg_stat_database_xact_commit{namespace="gitlab",datname="gitlabhq_production"}[$__rate_interval]))', "коммиты"),
    ('sum(rate(cnpg_pg_stat_database_xact_rollback{namespace="gitlab",datname="gitlabhq_production"}[$__rate_interval]))', "откаты")],
    unit="ops", decimals=1,
    description="Нагрузка на БД GitLab. Фон ~10 коммитов/с (Sidekiq); откаты — единицы в минуту. Резкий рост откатов — ошибки приложения."), w=12, h=7)

d.row("Нода n3")
d.add(timeseries("CPU ноды", [(f'100 * (1 - avg(rate(node_cpu_seconds_total{{mode="idle",{N3}}}[$__rate_interval])))', "занято")],
                 unit="percent", decimals=0, minv=0, maxv=100, legend="hidden", thresholds=steps((70, WARN), (90, CRIT)), threshold_line=True,
                 description="Занятость 4 ядер n3 (сам GitLab, Longhorn, Cilium). Устойчиво выше 70% — нехватка CPU, GitLab тормозит."), w=6, h=7)
d.add(timeseries("Память ноды", [(f'100 * (1 - node_memory_MemAvailable_bytes{{{N3}}} / node_memory_MemTotal_bytes{{{N3}}})', "занято")],
                 unit="percent", decimals=0, minv=0, maxv=100, legend="hidden", thresholds=steps((85, WARN), (95, CRIT)), threshold_line=True,
                 description="Занятая память n3 (всего 8 ГиБ, из них GitLab до 4,5). Выше 90% — риск вытеснения и OOM на ноде."), w=6, h=7)
d.add(timeseries("Диски ноды", [(f'100 * (1 - node_filesystem_avail_bytes{{{N3},mountpoint=~"/var|/var/mnt/longhorn"}} '
                                 f'/ node_filesystem_size_bytes{{{N3},mountpoint=~"/var|/var/mnt/longhorn"}})', "{{mountpoint}}")],
                 unit="percent", decimals=0, minv=0, maxv=100, thresholds=steps((80, WARN), (90, CRIT)), threshold_line=True,
                 description="Заполнение разделов n3: /var (32 ГиБ — образы, логи, etcd-подобное) и /var/mnt/longhorn (127 ГиБ — тома GitLab). "
                             "Выше 85% — чистить образы/логи или расширять диск."), w=6, h=7)
d.add(timeseries("Сеть ноды (eth0)", [
    (f'rate(node_network_receive_bytes_total{{{N3},device="eth0"}}[$__rate_interval])', "входящий"),
    (f'rate(node_network_transmit_bytes_total{{{N3},device="eth0"}}[$__rate_interval])', "исходящий")],
    unit="Bps", decimals=1,
    description="Трафик внешнего интерфейса n3: git clone/push, реестр, репликация томов Longhorn и туннель Cilium на остальные ноды."), w=6, h=7)

# =========================================================== Дашборд 2: Rails и Sidekiq
r = Dash("GitLab: Rails и Sidekiq", "git-rails", tags=["git", "gitlab"],
         description="Веб-приложение GitLab (Puma/Rails) и фоновые задачи (Sidekiq): запросы, латентность, очереди, память.")
PU = 'component="puma"'
SK = 'component="sidekiq"'

r.row("Сводка")
r.add(stat("Puma", f'max(up{{{PU}}})', unit="none", mappings=up_down_map(), thresholds=steps((1, GOOD), base=CRIT), color_mode="background",
           graph=False, text_size=28, description="Метрики Puma (Rails) собираются. DOWN — GitLab перезапускается или Puma упала."), w=4, h=4)
r.add(stat("Sidekiq", f'max(up{{{SK}}})', unit="none", mappings=up_down_map(), thresholds=steps((1, GOOD), base=CRIT), color_mode="background",
           graph=False, text_size=28, description="Метрики Sidekiq собираются. DOWN — фоновые задачи (почта GitLab, CI, импорт) не выполняются."), w=4, h=4)
r.add(stat("Apdex Rails (1 ч)", APDEX, unit="percentunit", decimals=1, thresholds=inv_steps((0.8, WARN), (0.95, GOOD)), graph=False,
           description="Доля запросов, уложившихся в целевое время (SLI GitLab). Ниже 95% — медленно, ниже 80% — плохо."), w=4, h=4)
r.add(stat("Задержка Rails p95", f'histogram_quantile(0.95, sum by (le)(rate(http_request_duration_seconds_bucket{{{PU}}}[30m])))', unit="s",
           decimals=2, thresholds=steps((1, WARN), (3, CRIT)), graph=False,
           description="95-й перцентиль времени ответа Rails за 30 минут. В покое около 0.1 с; секунды — перегрузка или медленная БД."), w=4, h=4)
r.add(stat("Ожидание задач Sidekiq", SK_WAIT, unit="s", decimals=2, thresholds=steps((10, WARN), (30, CRIT)), graph=False,
           description="Среднее время от постановки задачи до старта за 15 минут. Норма — доли секунды."), w=4, h=4)
r.add(stat("Ошибки задач (1 ч)", SK_FAIL_1H, unit="short", decimals=0, thresholds=steps((5, WARN), (20, CRIT)), graph=False,
           description="Задачи Sidekiq, завершившиеся ошибкой за час (они повторяются с задержкой). В норме 0."), w=4, h=4)

r.row("Puma / Rails")
r.add(timeseries("Запросы по статусам", [(f'sum by (status)(rate(http_requests_total{{{PU}}}[$__rate_interval]))', "{{status}}")],
                 unit="reqps", decimals=3, colors=False, stack=True,
                 description="Запросы Rails в секунду по классам ответа (не считая git и CI-опроса, их обрабатывает Workhorse). "
                             "Рост 5xx — ошибки приложения, смотреть логи `kubectl -n gitlab logs deploy/gitlab`."), w=6, h=8)
r.add(timeseries("Латентность Rails", [
    (f'histogram_quantile(0.5, sum by (le)(rate(http_request_duration_seconds_bucket{{{PU}}}[$__rate_interval])))', "p50"),
    (f'histogram_quantile(0.95, sum by (le)(rate(http_request_duration_seconds_bucket{{{PU}}}[$__rate_interval])))', "p95"),
    (f'histogram_quantile(0.99, sum by (le)(rate(http_request_duration_seconds_bucket{{{PU}}}[$__rate_interval])))', "p99")],
    unit="s", decimals=2,
    description="Перцентили времени обработки запроса в Rails. p50 около 0.06 с, p95 около 0.1 с; p95 выше секунды — GitLab тормозит."), w=6, h=8)
r.add(timeseries("Очередь запросов Puma", [
    (f'max(puma_queued_connections{{{PU}}})', "в очереди Puma"),
    (f'sum(gitlab_database_connection_pool_waiting{{{PU}}})', "ждут соединения с БД")],
    unit="short", decimals=0,
    description="Запросы, ожидающие свободный поток Puma, и потоки, ждущие соединение с PostgreSQL. В норме 0; устойчиво больше нуля — "
                "Puma перегружена (потоков мало), надо смотреть нагрузку."), w=6, h=8)
r.add(timeseries("Память процессов Ruby", [
    (f'sum(ruby_process_resident_memory_bytes{{{PU}}})', "Puma"), (f'sum(ruby_process_resident_memory_bytes{{{SK}}})', "Sidekiq"),
    (f'max(gitlab_memwd_max_memory_limit{{{PU}}})', "лимит watchdog (Puma)")],
    unit="bytes", decimals=1,
    description="Резидентная память Puma и Sidekiq и порог встроенного watchdog (около 2 ГиБ): при превышении GitLab перезапускает "
                "процесс. Обе линии у порога — подумать о лимитах (общий лимит пода 4,5 ГиБ)."), w=6, h=8)

r.row("Sidekiq")
r.add(timeseries("Задачи в секунду", [
    (f'sum(rate(sidekiq_jobs_completion_seconds_count{{{SK},job_status="done"}}[$__rate_interval]))', "выполнено"),
    (f'sum(rate(sidekiq_jobs_completion_seconds_count{{{SK},job_status="fail"}}[$__rate_interval]))', "с ошибкой"),
    (f'sum(rate(sidekiq_enqueued_jobs_total{{{SK}}}[$__rate_interval]))', "поставлено")],
    unit="ops", decimals=2,
    description="Поток фоновых задач. «Поставлено» долго выше «выполнено» — очередь растёт; «с ошибкой» должно быть около нуля."), w=6, h=8)
r.add(timeseries("Занятость Sidekiq", [
    (f'sum(sidekiq_running_jobs{{{SK}}})', "задач выполняется"), (f'max(sidekiq_concurrency{{{SK}}})', "потоков всего")],
    unit="short", decimals=0,
    description="Сколько задач выполняется сейчас и сколько потоков у Sidekiq (5). Упор в потолок надолго — задачи ждут в очереди."), w=6, h=8)
r.add(timeseries("Ожидание в очереди", [(f'sum by (urgency)(rate(sidekiq_jobs_queue_duration_seconds_sum{{{SK}}}[$__rate_interval])) '
                                          f'/ sum by (urgency)(rate(sidekiq_jobs_queue_duration_seconds_count{{{SK}}}[$__rate_interval]))', "{{urgency}}")],
                 unit="s", decimals=2, colors=False,
                 description="Среднее время от постановки задачи до старта по срочности (high/low/throttled). У high должно быть доли секунды; "
                             "рост — Sidekiq не успевает."), w=6, h=8)
r.add(timeseries("Время выполнения задач", [(f'sum by (urgency)(rate(sidekiq_jobs_completion_seconds_sum{{{SK}}}[$__rate_interval])) '
                                              f'/ sum by (urgency)(rate(sidekiq_jobs_completion_seconds_count{{{SK}}}[$__rate_interval]))', "{{urgency}}")],
                 unit="s", decimals=2, colors=False,
                 description="Среднее время выполнения задач по срочности. Резкий рост у high/low — медленная БД, Gitaly или Redis."), w=6, h=8)

# =========================================================== Дашборд 3: Gitaly, Workhorse, Redis, Registry
v = Dash("GitLab: Gitaly, Workhorse, Redis, Registry", "git-services", tags=["git", "gitlab"],
         description="Хранилище репозиториев (Gitaly), входной прокси (Workhorse), Redis и Container Registry GitLab.")
GY, WH, RD, RG = 'component="gitaly"', 'component="workhorse"', 'component="redis"', 'component="registry"'

v.row("Сводка")
v.add(stat("Gitaly", f'max(up{{{GY}}})', unit="none", mappings=up_down_map(), thresholds=steps((1, GOOD), base=CRIT), color_mode="background",
           graph=False, text_size=28, description="Метрики Gitaly собираются. DOWN — репозитории недоступны (clone/push/веб)."), w=6, h=4)
v.add(stat("Workhorse", f'max(up{{{WH}}})', unit="none", mappings=up_down_map(), thresholds=steps((1, GOOD), base=CRIT), color_mode="background",
           graph=False, text_size=28, description="Метрики Workhorse собираются. DOWN — вход в GitLab (веб, git по HTTP, CI-раннеры) не работает."), w=6, h=4)
v.add(stat("Redis", f'min(redis_up{{{RD}}})', unit="none", mappings=up_down_map(), thresholds=steps((1, GOOD), base=CRIT), color_mode="background",
           graph=False, text_size=28, description="Redis отвечает экспортёру (redis_up). DOWN — сессии, кэш и очереди Sidekiq не работают."), w=6, h=4)
v.add(stat("Registry", f'max(up{{{RG}}})', unit="none", mappings=up_down_map(), thresholds=steps((1, GOOD), base=CRIT), color_mode="background",
           graph=False, text_size=28, description="Метрики Container Registry собираются. DOWN — docker pull/push не работают."), w=6, h=4)

v.row("Gitaly")
v.add(timeseries("RPC в секунду (топ-5)", [(f'topk(5, sum by (grpc_method)(rate(grpc_server_handled_total{{{GY}}}[$__rate_interval])))', "{{grpc_method}}")],
                 unit="ops", decimals=3, colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Самые частые методы Gitaly. В покое почти ноль; всплески при clone/push, в CI и индексации."), w=6, h=8)
v.add(timeseries("Ошибки RPC (в час)", [
    (f'sum(increase(grpc_server_handled_total{{{GY},grpc_code=~"{GITALY_BAD}"}}[1h]))', "серьёзные"),
    (f'sum(increase(grpc_server_handled_total{{{GY},grpc_code=~"InvalidArgument|NotFound|FailedPrecondition|PermissionDenied|Aborted"}}[1h]))', "клиентские")],
    unit="short", decimals=0,
    description="Серьёзные (Internal, Unavailable, DataLoss, DeadlineExceeded…) — проблемы хранилища, в норме 0. "
                "Клиентские (NotFound и т.п.) — обычный фон и ошибки запросов."), w=6, h=8)
v.add(timeseries("Git-процессы Gitaly", [
    (f'sum(gitaly_commands_running{{{GY}}})', "git-команд"), (f'sum(gitaly_pack_objects_in_progress{{{GY}}})', "pack-objects"),
    (f'sum(gitaly_pack_objects_queued{{{GY}}})', "pack-objects в очереди"), (f'sum(gitaly_catfile_processes{{{GY}}})', "cat-file")],
    unit="short", decimals=0,
    description="Работающие git-процессы. Очередь pack-objects устойчиво больше нуля — упор в лимит параллелизма при clone/fetch."), w=6, h=8)
v.add(timeseries("Трафик Git", [
    (f'sum(rate(gitaly_pack_objects_served_bytes_total{{{GY}}}[$__rate_interval]))', "отдано клиентам"),
    (f'sum(rate(gitaly_pack_objects_generated_bytes_total{{{GY}}}[$__rate_interval]))', "сгенерировано pack-objects")],
    unit="Bps", decimals=1,
    description="Данные, отдаваемые при clone/fetch. Всплески — клонирования больших репозиториев и CI."), w=6, h=8)

v.row("Workhorse")
v.add(timeseries("HTTP по кодам", [(f'sum by (code)(rate(gitlab_workhorse_http_requests_total{{{WH}}}[$__rate_interval]))', "{{code}}")],
                 unit="reqps", decimals=3, colors=False, stack=True,
                 description="Запросы на входе GitLab в секунду по кодам. Основа — опрос CI-раннеров (204). Код 502 — Rails не ответил "
                             "(бывает при перезапуске), 5xx устойчиво — проблема."), w=6, h=8)
v.add(timeseries("Латентность Workhorse", [
    (f'histogram_quantile(0.5, sum by (le)(rate(gitlab_workhorse_http_request_duration_seconds_bucket{{{WH}}}[$__rate_interval])))', "p50"),
    (f'histogram_quantile(0.95, sum by (le)(rate(gitlab_workhorse_http_request_duration_seconds_bucket{{{WH}}}[$__rate_interval])))', "p95")],
    unit="s", decimals=3, description="Время обработки запросов на входе. Рост p95 — медленный Rails или Gitaly."), w=6, h=8)
v.add(timeseries("Запросы в работе", [
    (f'sum(gitlab_workhorse_http_in_flight_requests{{{WH}}})', "HTTP в работе"),
    (f'sum(gitlab_workhorse_git_http_sessions_active{{{WH}}})', "git по HTTP")],
    unit="short", decimals=0, description="Одновременные запросы и git-сессии по HTTP (clone/push). В покое 0–2."), w=6, h=8)
v.add(timeseries("Трафик Workhorse", [
    (f'sum(rate(gitlab_workhorse_http_request_size_bytes_sum{{{WH}}}[$__rate_interval]))', "входящий"),
    (f'sum(rate(gitlab_workhorse_http_response_size_bytes_sum{{{WH}}}[$__rate_interval]))', "исходящий")],
    unit="Bps", decimals=1, description="Объём HTTP-запросов и ответов на входе GitLab (без git по SSH)."), w=6, h=8)

v.row("Redis")
v.add(timeseries("Память Redis", [(f'sum(redis_memory_used_bytes{{{RD}}})', "используется"), (f'sum(redis_memory_used_rss_bytes{{{RD}}})', "RSS")],
                 unit="bytes", decimals=1,
                 description="Память Redis внутри пода GitLab (около 20 МиБ). Лимит maxmemory не задан, поэтому следим за абсолютным ростом: "
                             "алерт при 1 ГиБ."), w=6, h=7)
v.add(timeseries("Клиенты Redis", [(f'sum(redis_connected_clients{{{RD}}})', "подключено"), (f'sum(redis_blocked_clients{{{RD}}})', "заблокировано (ждут)")],
                 unit="short", decimals=0,
                 description="Подключения к Redis (Puma, Sidekiq, Workhorse) и клиенты в блокирующем ожидании (Sidekiq BRPOP — это нормально)."), w=6, h=7)
v.add(timeseries("Команды в секунду", [(f'sum(rate(redis_commands_processed_total{{{RD}}}[$__rate_interval]))', "команд/с")],
                 unit="ops", decimals=0, legend="hidden",
                 description="Нагрузка на Redis, в покое около 200/с. Рост на порядок — всплеск активности Sidekiq или Rails."), w=6, h=7)
v.add(timeseries("Ключи", [(f'sum(redis_db_keys{{{RD}}})', "ключей")], unit="short", decimals=0, legend="hidden",
                 description="Всего ключей во всех базах Redis (около 30 тыс.). Неограниченный рост — утечка (не истекают TTL)."), w=6, h=7)

v.row("Container Registry")
v.add(timeseries("Запросы по кодам", [(f'sum by (code)(rate(registry_http_requests_total{{{RG}}}[$__rate_interval]))', "{{code}}")],
                 unit="reqps", decimals=3, colors=False, stack=True,
                 description="Запросы к registry.example.com по кодам. 401 — проба доступности и неавторизованные обращения (норма); "
                             "5xx — сбой registry или хранилища."), w=12, h=7)
v.add(timeseries("Латентность Registry", [
    (f'histogram_quantile(0.5, sum by (le)(rate(registry_http_request_duration_seconds_bucket{{{RG}}}[$__rate_interval])))', "p50"),
    (f'histogram_quantile(0.95, sum by (le)(rate(registry_http_request_duration_seconds_bucket{{{RG}}}[$__rate_interval])))', "p95")],
    unit="s", decimals=3,
    description="p95 времени ответа registry (миллисекунды; push больших образов — секунды)."), w=12, h=7)

# =========================================================== Алерты
# Алертов «память у лимита» и «Puma перегружен» нет намеренно (22.12): на n3 (8 ГБ) это штатное состояние (медиана памяти GitLab
# 92% лимита), сделать с этим нечего. Настоящий сбой ловят OOM-kill на ноде, рестарты, «под не Ready», пробы и 5xx. Графики остались.
rules = [
    alert("git-ssh-down", "GitLab: SSH :22 недоступен",
          f'probe_success{{job="probe-tcp",{SSH}}} == 0', for_="5m", severity="warning",
          summary="git.example.com:22 (git по SSH) не отвечает (проба с n3)",
          description="TCP-проба порта 22 git.example.com не проходит 5 минут: git clone/push по SSH не работают. Веб при этом может быть жив. "
                      "Что делать: `kubectl -n gitlab get pod`, haproxy/hostPort на n3, проверить с внешнего хоста `nc -vz git.example.com 22`. "
                      "Если веб тоже лежит — смотреть ноду n3 (плановая перезагрузка?)."),
    alert("git-pod-notready", "GitLab: под не Ready",
          'kube_pod_status_ready{exported_namespace="gitlab",condition="true"} == 0', for_="10m", severity="critical",
          summary="Под {{ $labels.exported_pod }} (ns gitlab) не Ready более 10 минут",
          description="Под GitLab или его PostgreSQL (gitlab-db) не готов: GitLab недоступен. Запуск после рестарта занимает несколько минут, "
                      "дольше 10 — это сбой. Что делать: `kubectl -n gitlab describe pod {{ $labels.exported_pod }}`, "
                      "`kubectl -n gitlab logs {{ $labels.exported_pod }} --tail=100`; проверить ноду n3 и том Longhorn."),
    alert("git-container-restarts", "GitLab: контейнеры перезапускаются",
          'increase(kube_pod_container_status_restarts_total{exported_namespace="gitlab"}[30m]) >= 2', for_="5m", severity="warning",
          summary="Контейнер {{ $labels.exported_container }} в поде {{ $labels.exported_pod }} (ns gitlab) перезапускался 2+ раза за 30 минут",
          description="Контейнер падает повторно (OOM, ошибка конфигурации, проблемы с томом). Что делать: "
                      "`kubectl -n gitlab describe pod {{ $labels.exported_pod }}` (Last State/Reason), "
                      "`kubectl -n gitlab logs {{ $labels.exported_pod }} --previous`; сравнить с графиком памяти на дашборде «GitLab: доступность и ресурсы»."),
    alert("git-metrics-down", "GitLab: метрики компонента не собираются",
          f'up{{namespace="gitlab",component=~"{COMPS}"}} == 0', for_="10m", severity="warning",
          summary="Компонент GitLab {{ $labels.component }} не отдаёт метрики более 10 минут",
          description="Цель сбора (puma, sidekiq, gitaly, workhorse, redis, registry) недоступна: процесс внутри пода упал или завис "
                      "(GitLab может быть частично нерабочим). Что делать: `kubectl -n gitlab logs deploy/gitlab --tail=100`, "
                      "`kubectl -n gitlab exec deploy/gitlab -- gitlab-ctl status`, сравнить с пробами на дашборде «GitLab: обзор»."),
    alert("git-redis-down", "GitLab: Redis не отвечает",
          'redis_up{namespace="gitlab"} == 0', for_="3m", severity="critical",
          summary="Redis GitLab не отвечает экспортёру",
          description="Redis внутри пода GitLab недоступен: сессии, кэш и очереди Sidekiq не работают, GitLab отдаёт ошибки. "
                      "Что делать: `kubectl -n gitlab exec deploy/gitlab -- gitlab-ctl status redis`, логи пода, память пода (OOM)."),
    alert("git-redis-memory", "GitLab: Redis разросся в памяти",
          'redis_memory_used_bytes{namespace="gitlab"} > 1073741824', for_="15m", severity="warning",
          summary="Redis GitLab занимает более 1 ГиБ памяти",
          description="Обычно Redis занимает около 20 МиБ; лимит maxmemory не задан, а память у пода и ноды n3 тесная, поэтому рост до гигабайта — "
                      "утечка ключей или забитые очереди Sidekiq. Что делать: дашборд «GitLab: Gitaly, Workhorse, Redis, Registry» (ключи, клиенты), "
                      "`kubectl -n gitlab exec deploy/gitlab -- gitlab-redis-cli info memory`."),
    alert("git-sidekiq-latency", "GitLab: большая задержка задач Sidekiq",
          f'{SK_WAIT} > 30', for_="15m", severity="warning",
          summary="Задачи Sidekiq ждут старта в среднем более 30 секунд",
          description="В норме задача стартует за доли секунды (потоков у Sidekiq всего 5). Задержка в десятки секунд — Sidekiq не успевает "
                      "(тяжёлые задачи импорта/CI) или медленная БД. Что делать: дашборд «GitLab: Rails и Sidekiq» (занятость, время выполнения), "
                      "админка GitLab -> Monitoring -> Background jobs."),
    alert("git-sidekiq-backlog", "GitLab: очередь Sidekiq растёт",
          'sum(increase(sidekiq_enqueued_jobs_total[1h])) - sum(increase(sidekiq_jobs_completion_seconds_count[1h])) > 150',
          for_="20m", severity="warning",
          summary="Очередь Sidekiq растёт: за час поставлено на 150+ задач больше, чем выполнено",
          description="Прямой метрики длины очереди нет (gitlab-exporter выключен), поэтому смотрим разницу «поставлено - выполнено» за час: "
                      "в норме около нуля. Если Sidekiq вообще остановился, задержка не считается, а эта разница растёт. "
                      "Что делать: проверить `up` Sidekiq, логи пода, занятость потоков на дашборде «GitLab: Rails и Sidekiq»."),
    alert("git-sidekiq-failures", "GitLab: много ошибок в задачах Sidekiq",
          'sum(increase(sidekiq_jobs_completion_seconds_count{job_status="fail"}[30m])) > 20', for_="10m", severity="warning",
          summary="Более 20 задач Sidekiq завершились ошибкой за 30 минут",
          description="В норме ошибок нет (после запуска 0). Всплеск — сломанная интеграция, недоступны БД/Gitaly/Redis или баг в задаче. "
                      "Что делать: админка GitLab -> Monitoring -> Background jobs -> Retries, логи Sidekiq в поде GitLab."),
    alert("git-workhorse-5xx", "GitLab: ответы 5xx на входе",
          '(sum(increase(gitlab_workhorse_http_requests_total{code=~"5.."}[10m])) / sum(increase(gitlab_workhorse_http_requests_total[10m]))) > 0.1 '
          'and sum(increase(gitlab_workhorse_http_requests_total[10m])) >= 10',
          for_="10m", severity="warning",
          summary="Более 10% ответов GitLab (Workhorse) за 10 минут — 5xx",
          description="Workhorse отвечает ошибками (чаще 502: Rails/Puma не отвечает). Единичные 502 при перезапуске пода — норма, поэтому "
                      "условие держится 10 минут. Что делать: состояние пода gitlab, память (Puma watchdog), логи Puma и Workhorse, "
                      "дашборд «GitLab: Rails и Sidekiq»."),
    alert("git-puma-5xx", "GitLab: Rails отдаёт 5xx",
          'sum(increase(http_requests_total{component="puma",status="5xx"}[15m])) >= 5', for_="5m", severity="warning",
          summary="Rails (Puma) вернул 5 и более ответов 5xx за 15 минут",
          description="Ошибки приложения Rails (500/503). Что делать: посмотреть production.log в поде GitLab (gitlab-rails), "
                      "проверить БД gitlab-db и Redis, свежие изменения конфигурации."),
    alert("git-gitaly-errors", "GitLab: ошибки Gitaly",
          f'sum(increase(grpc_server_handled_total{{component="gitaly",grpc_code=~"{GITALY_BAD}"}}[15m])) >= 5', for_="10m", severity="warning",
          summary="Gitaly вернул 5+ серьёзных ошибок RPC за 15 минут",
          description="Ошибки Internal/Unavailable/DataLoss/DeadlineExceeded/Unknown в хранилище репозиториев: возможны сбои clone/push или повреждение. "
                      "Что делать: логи Gitaly в поде GitLab, свободное место тома gitlab-data, дашборд «GitLab: Gitaly, Workhorse, Redis, Registry»."),
    alert("git-registry-5xx", "GitLab: Container Registry отвечает 5xx",
          'sum(increase(registry_http_requests_total{code=~"5.."}[15m])) >= 3', for_="5m", severity="warning",
          summary="Container Registry вернул 3+ ответов 5xx за 15 минут",
          description="Registry (registry.example.com) отдаёт серверные ошибки: docker push/pull могут падать. Что делать: логи registry в поде GitLab, "
                      "доступность БД registry/хранилища, место на томе gitlab-data."),
]

HDR = ("Сгенерировано apps/git/dashboards.py — НЕ ПРАВИТЬ РУКАМИ (правьте генератор и запустите: python3 -I apps/git/dashboards.py).\n"
       "Применяет apps/monitoring/dashboards.sh. Папка Grafana: f-git.")

write_yaml(os.path.join(HERE, "dashboards.yaml"), [d.manifest(NS, FOLDER), r.manifest(NS, FOLDER), v.manifest(NS, FOLDER)],
           header=HDR + "\nДашборды: «GitLab: обзор» (git-overview), «GitLab: Rails и Sidekiq» (git-rails), «GitLab: Gitaly, Workhorse, Redis, Registry» (git-services).")
write_yaml(os.path.join(HERE, "alerts.yaml"), [rule_group_manifest("git-alerts", NS, FOLDER, rules)],
           header=HDR + "\nПравила алертов GitLab. HTTPS-пробы, сроки TLS и общее заполнение PVC ведёт агент мониторинга.")
