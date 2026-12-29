#!/usr/bin/env python3
"""Генератор дашборда и алертов Grafana для cert-manager.

Запуск: python3 -I operators/cert-manager/dashboards.py  -> пишет dashboards.yaml и alerts.yaml рядом со скриптом.
Метрики: job cert-manager (контроллер), cainjector, webhook в namespace cert-manager. Метка namespace у certmanager_certificate_*
— это namespace скрейпа (cert-manager), настоящий namespace Certificate лежит в exported_namespace.
Правила оформления — apps/monitoring/dashgen/README.md.
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../../apps/monitoring/dashgen"))
from dash import *  # noqa: E402,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "cert-manager", "f-network"

# Дней до истечения каждого Certificate (метки exported_namespace, name, issuer_*)
DAYS = "(certmanager_certificate_expiration_timestamp_seconds - time()) / 86400"
RENEW_DAYS = "(certmanager_certificate_renewal_timestamp_seconds - time()) / 86400"
CMNS = 'namespace="cert-manager"'
# красный < 5 дней, оранжевый 5–14, жёлтый 14–30 (продление уже должно было пройти), зелёный 30+
EXP_STEPS = inv_steps((5, SERIOUS), (14, WARN), (30, GOOD))


def color_series(panel, mapping):
    for key, color in mapping.items():
        panel["fieldConfig"]["overrides"].append(
            {"matcher": {"id": "byName", "options": key},
             "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": color}}]})
    return panel


d = Dash("cert-manager", "certmgr-overview", tags=["network", "certificates"], time_from="now-7d",
         description="Сертификаты Let's Encrypt кластера: готовность, сколько дней до истечения, продление, ACME и состояние "
                     "контроллера cert-manager. cert-manager продлевает сертификаты за 30 дней до конца (срок жизни 90 дней).")

d.row("Сводка")
d.add(stat("Сертификатов", 'count(certmanager_certificate_ready_status{condition="True"})', unit="none", decimals=0, graph=False,
           description="Сколько ресурсов Certificate под управлением cert-manager (по одному на домен: gateway, почта)."), w=4, h=4)
d.add(stat("Не Ready", 'count(certmanager_certificate_ready_status{condition="True"} == 0) or vector(0)', unit="none", decimals=0,
           graph=False, thresholds=steps((1, CRIT)),
           description="Сколько Certificate не в состоянии Ready. Должно быть 0. Не Ready — выпуск или продление зависло "
                       "(смотреть kubectl describe certificate/order/challenge)."), w=4, h=4)
d.add(stat("Ближайшее истечение", f'min({DAYS})', unit="d", decimals=0, graph=False,
           thresholds=EXP_STEPS,
           description="Дней до истечения самого скорого сертификата. Зелёный — 30+ дней, жёлтый 14–30 (продление уже должно было "
                       "пройти!), оранжевый 5–14, красный < 5. В норме после продлений — около 60–90."), w=4, h=4)
d.add(stat("Продление просрочено", f'count({RENEW_DAYS} < -1) or vector(0)', unit="none", decimals=0, graph=False,
           thresholds=steps((1, WARN)),
           description="Сколько сертификатов уже больше суток находятся за точкой продления (renewal time), а новый не выпущен. "
                       "В норме 0: cert-manager продлевает сразу."), w=4, h=4)
d.add(stat("ClusterIssuer", 'min(certmanager_clusterissuer_ready_status{condition="True"})', unit="none", graph=False,
           mappings=up_down_map("READY", "НЕ READY"), thresholds=steps((1, GOOD), base=CRIT),
           description="Готовность ClusterIssuer (letsencrypt-prod и letsencrypt-staging): аккаунт ACME зарегистрирован. "
                       "НЕ READY — новые сертификаты выпускаться не будут."), w=4, h=4)
d.add(stat("Компоненты", f'min(up{{{CMNS},job=~"cert-manager|cainjector|webhook"}})', unit="none", graph=False,
           mappings=up_down_map("UP", "DOWN"), thresholds=steps((1, GOOD), base=CRIT),
           description="Контроллер, cainjector и webhook отвечают на сбор метрик. DOWN — смотреть kubectl -n cert-manager get pods."),
      w=4, h=4)

d.row("Сертификаты")
d.add(bargauge("Дней до истечения", f"sort({DAYS})", unit="d", decimals=0, legend="{{exported_namespace}}/{{name}}", minv=0, maxv=90,
               thresholds=EXP_STEPS,
               description="Запас по сроку у каждого Certificate, ближайшие истечения сверху. Зелёный — 30+ дней; в диапазоне 14–30 "
                           "продление уже должно было пройти; ниже 14 — алерт, ниже 5 — критично."), w=12, h=10)
d.add(table("Все Certificate",
            [("max by (exported_namespace, name)(certmanager_certificate_ready_status{condition=\"True\"})", ""),
             (f"max by (exported_namespace, name)({DAYS})", ""),
             (f"max by (exported_namespace, name)({RENEW_DAYS})", ""),
             ("max by (exported_namespace, name)(certmanager_certificate_not_after_timestamp_seconds) * 1000", "")],
            description="Сводка по каждому сертификату: готовность, дней до истечения, дней до начала продления (минус — "
                        "продление уже пора), дата истечения. Отсортировано по близости истечения.",
            rename={"exported_namespace": "Namespace", "name": "Certificate", "Value #A": "Статус", "Value #B": "Дней до конца",
                    "Value #C": "До продления, дней", "Value #D": "Истекает"},
            sort_by="Дней до конца", desc=False,
            overrides=[
                {"matcher": {"id": "byName", "options": "Статус"},
                 "properties": [{"id": "mappings", "value": up_down_map("READY", "НЕ READY")},
                                {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                                {"id": "thresholds", "value": steps((1, GOOD), base=CRIT)}]},
                {"matcher": {"id": "byName", "options": "Дней до конца"},
                 "properties": [{"id": "unit", "value": "d"}, {"id": "decimals", "value": 1},
                                {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                                {"id": "thresholds", "value": EXP_STEPS}]},
                {"matcher": {"id": "byName", "options": "До продления, дней"},
                 "properties": [{"id": "unit", "value": "d"}, {"id": "decimals", "value": 1}]},
                {"matcher": {"id": "byName", "options": "Истекает"},
                 "properties": [{"id": "unit", "value": "dateTimeAsLocal"}]},
            ]), w=12, h=10)

d.row("Продление и ACME")
d.add(timeseries("Запас по сроку: мин / средний / макс",
                 [(f"min({DAYS})", "минимум"), (f"avg({DAYS})", "среднее"), (f"max({DAYS})", "максимум")],
                 unit="d", decimals=0, legend="table", calcs=["lastNotNull", "min", "max"], minv=0,
                 description="Сколько дней до истечения у сертификатов (по всем Certificate). «Пила» вниз-вверх — нормальное продление: "
                             "минимум не должен опускаться ниже ~30 дней. Линия, ушедшая под 14 дней, — продление сломано."),
      w=8, h=7)
d.add(color_series(
    timeseries("ACME-запросы к Let's Encrypt",
               [('sum(increase(certmanager_http_acme_client_request_count{status=~"[23].."}[$__rate_interval])) or vector(0)', "успешные (2xx/3xx)"),
                ('sum(increase(certmanager_http_acme_client_request_count{status!~"[23].."}[$__rate_interval])) or vector(0)', "ошибки (4xx/5xx)")],
               unit="none", decimals=0, legend="table", calcs=["lastNotNull", "max"],
               description="Запросы cert-manager к ACME-серверам Let's Encrypt за интервал. Сейчас идут только при регистрации "
                           "аккаунта и продлении; ошибки (красная линия) — отказ, rate limit или проблема с DNS/HTTP-проверкой."),
    {"ошибки (4xx/5xx)": CRIT}), w=8, h=7)
d.add(bargauge("Время ACME-запроса, среднее",
               'sum by (action)(certmanager_http_acme_client_request_duration_seconds_sum) '
               '/ sum by (action)(certmanager_http_acme_client_request_duration_seconds_count)',
               unit="s", decimals=2, legend="{{action}}", minv=0, thresholds=steps((3, WARN), (10, CRIT)),
               description="Среднее время ответа Let's Encrypt по типам запросов с момента запуска контроллера "
                           "(отдельной метрики длительности выпуска сертификата в cert-manager нет). Норма — доли секунды; "
                           "десятки секунд — сеть до acme-v02.api.letsencrypt.org."), w=8, h=7)

d.row("Контроллеры")
d.add(state_timeline("Состояние компонентов", [(f'up{{{CMNS},job=~"cert-manager|cainjector|webhook"}}', "{{job}}")],
                     description="UP/DOWN контроллера, cainjector и webhook по времени. Красные полосы — перезапуски или простой."),
      w=8, h=6)
d.add(timeseries("Ошибки синхронизации контроллеров",
                 [('sum by (controller)(increase(certmanager_controller_sync_error_count[$__rate_interval]))', "{{controller}}")],
                 unit="none", decimals=0, colors=False, legend="table", calcs=["max", "lastNotNull"],
                 description="Сколько раз контроллер (orders, challenges, certificaterequests…) завершил синхронизацию ошибкой. "
                             "Одиночные ошибки при повторах нормальны (конфликты записи); серия — выпуск не идёт, смотреть "
                             "kubectl -n cert-manager logs deploy/cert-manager."), w=8, h=6)
d.add(color_series(
    timeseries("Webhook: запросы по кодам",
               [(f'sum by (code)(rate(controller_runtime_webhook_requests_total{{{CMNS}}}[$__rate_interval]))', "{{code}}")],
               unit="reqps", decimals=3, colors=False, stack=True, legend="table", calcs=["lastNotNull", "max"],
               description="Админ-запросы к webhook cert-manager (проверка и мутация Certificate/Issuer). Код 500 (красный) — "
                           "ресурсы cert-manager не принимаются."),
    {"200": GOOD, "500": CRIT}), w=8, h=6)
d.add(timeseries("Cainjector: очередь и ошибки",
                 [(f'sum(workqueue_depth{{{CMNS},job="cainjector"}})', "очередь (глубина)"),
                  (f'sum(increase(controller_runtime_reconcile_total{{{CMNS},job="cainjector",result="error"}}[$__rate_interval]))', "ошибки reconcile")],
                 unit="none", decimals=0, legend="table", calcs=["lastNotNull", "max"],
                 description="Очередь cainjector (вставка CA-бандлов в webhook-конфигурации) и ошибки его reconcile. Очередь должна быть "
                             "около нуля. Отдельной очереди у контроллера cert-manager метрики не отдают."), w=12, h=6)
d.add(timeseries("Память компонентов",
                 [(f'sum by (job)(process_resident_memory_bytes{{{CMNS}}})', "{{job}}")],
                 unit="bytes", colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Резидентная память контроллера, cainjector и webhook. Рост без остановки — утечка; в норме 20–70 МБ."),
      w=12, h=6)

write_yaml(os.path.join(HERE, "dashboards.yaml"), [d.manifest(NS, FOLDER)],
           header="Дашборд Grafana для cert-manager (сертификаты, продление, ACME, контроллеры).\n"
                  "Сгенерировано operators/cert-manager/dashboards.py — НЕ ПРАВИТЬ РУКАМИ, править генератор и запускать заново.\n"
                  "Применяет apps/monitoring/dashboards.sh (namespace cert-manager, папка Grafana f-network).")

# =============================================================== алерты
rules = [
    alert("certmgr-cert-not-ready", "cert-manager: сертификат не Ready",
          'certmanager_certificate_ready_status{condition="True"} == 0', "15m", "warning",
          "Сертификат {{ $labels.exported_namespace }}/{{ $labels.name }} не Ready уже 15+ минут",
          "Выпуск или продление не завершаются. Пока старый сертификат действует, сайт работает, но срок идёт. Диагностика: "
          "kubectl -n {{ $labels.exported_namespace }} describe certificate {{ $labels.name }}; kubectl get certificaterequest,order,challenge -A; "
          "kubectl -n cert-manager logs deploy/cert-manager. Типичные причины: DNS домена не указывает на кластер, HTTP-01 не доходит "
          "до solver-пода (Gateway/NetworkPolicy), лимиты Let's Encrypt."),
    alert("certmgr-renewal-overdue", "cert-manager: продление просрочено",
          'time() - certmanager_certificate_renewal_timestamp_seconds > 2 * 86400', "1h", "warning",
          "Сертификат {{ $labels.exported_namespace }}/{{ $labels.name }}: точка продления прошла 2+ суток назад, а новый не выпущен",
          "cert-manager должен продлевать сертификат сразу после точки renewal (за 30 дней до конца). Раннее предупреждение: "
          "до истечения ещё около 4 недель. Проверить: kubectl -n {{ $labels.exported_namespace }} describe certificate {{ $labels.name }}; "
          "kubectl get order,challenge -A; логи kubectl -n cert-manager logs deploy/cert-manager."),
    alert("certmgr-expiry-14d", "cert-manager: сертификат истекает < 14 дней",
          f"({DAYS} < 14) and ({DAYS} >= 5)", "30m", "warning",
          "Сертификат {{ $labels.exported_namespace }}/{{ $labels.name }} истекает меньше чем через 14 дней",
          "Продление должно было пройти за 30 дней до конца, значит оно не работает. Срочно разобраться, пока не стало критично: "
          "kubectl -n {{ $labels.exported_namespace }} describe certificate {{ $labels.name }}; kubectl get order,challenge -A; "
          "kubectl -n cert-manager logs deploy/cert-manager. Принудительно перевыпустить: cmctl renew {{ $labels.name }} -n {{ $labels.exported_namespace }}."),
    alert("certmgr-expiry-5d", "cert-manager: сертификат истекает < 5 дней",
          f"{DAYS} < 5", "10m", "critical",
          "КРИТИЧНО: сертификат {{ $labels.exported_namespace }}/{{ $labels.name }} истекает меньше чем через 5 дней",
          "Через несколько дней сайт покажет клиентам ошибку сертификата (а для почты — отказ TLS). Перевыпустить вручную: "
          "cmctl renew {{ $labels.name }} -n {{ $labels.exported_namespace }} (или kubectl delete secret с TLS — cert-manager выпустит заново), "
          "затем проверить kubectl get certificate -A и рестарт cilium-envoy/stalwart, если сертификат не подхватился."),
    alert("certmgr-acme-errors", "cert-manager: ошибки ACME",
          'sum by (host, action, status)(increase(certmanager_http_acme_client_request_count{status!~"[23].."}[30m])) > 0', "5m", "warning",
          "cert-manager: ACME-сервер {{ $labels.host }} отвечает ошибкой {{ $labels.status }} на {{ $labels.action }}",
          "Let's Encrypt вернул 4xx/5xx на запрос cert-manager. 429 — исчерпан лимит выпусков (подождать, не пересоздавать "
          "Certificate), 400/403 — отклонена проверка домена, 5xx — проблемы у Let's Encrypt. Логи: kubectl -n cert-manager logs deploy/cert-manager | grep -i acme; "
          "kubectl get challenge,order -A."),
    alert("certmgr-issuance-errors", "cert-manager: ошибки выпуска",
          'sum by (controller)(increase(certmanager_controller_sync_error_count{controller=~"orders|challenges|certificaterequests.*|certificates.*"}[30m])) >= 3',
          "5m", "warning",
          "cert-manager: контроллер {{ $labels.controller }} повторяет ошибки выпуска (3+ за 30 минут)",
          "Несколько ошибок подряд в цепочке выпуска сертификата (order/challenge/request). Одиночная ошибка при повторе — норма, "
          "серия — нет. Проверить: kubectl get certificaterequest,order,challenge -A; kubectl describe challenge <имя> "
          "(поле Reason); логи kubectl -n cert-manager logs deploy/cert-manager."),
    alert("certmgr-component-down", "cert-manager: компонент недоступен",
          f'up{{{CMNS},job=~"cert-manager|cainjector|webhook"}} == 0 or absent(up{{{CMNS},job="cert-manager"}})', "10m", "warning",
          "cert-manager: компонент {{ $labels.job }} недоступен",
          "Контроллер, cainjector или webhook не отвечает 10+ минут (или контроллер пропал совсем). Без контроллера сертификаты "
          "не продлеваются; без webhook нельзя создавать Certificate; без cainjector устаревает CA в webhook-конфигурациях. "
          "Проверить: kubectl -n cert-manager get pods -o wide; kubectl -n cert-manager describe pod <имя>; kubectl -n cert-manager logs <имя>."),
]
write_yaml(os.path.join(HERE, "alerts.yaml"), [rule_group_manifest("certmanager", NS, FOLDER, rules)],
           header="Алерты Grafana для cert-manager (готовность, продление, срок действия, ACME, компоненты).\n"
                  "Сгенерировано operators/cert-manager/dashboards.py — НЕ ПРАВИТЬ РУКАМИ. Доставка — корневая политика (Telegram).")
