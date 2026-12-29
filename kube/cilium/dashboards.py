#!/usr/bin/env python3
"""Генератор дашбордов и алертов Grafana для Cilium (агенты, operator, Hubble, Envoy/Gateway).

Запуск: python3 -I kube/cilium/dashboards.py  -> пишет dashboards.yaml и alerts.yaml рядом со скриптом.
Метрики: job cilium-agent / cilium-envoy / cilium-operator / hubble-metrics (VictoriaMetrics, метка node есть у всех, кроме operator).
Правила оформления — apps/monitoring/dashgen/README.md.
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../../apps/monitoring/dashgen"))
from dash import *  # noqa: E402,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "kube-system", "f-network"

ENVOY_LST = 'envoy_http_conn_manager_prefix=~"listener-.*"'          # листенеры шлюза (HTTPS = listener-secure, HTTP = listener-insecure)
GW = "gateway/cilium-gateway-public/"                                  # префикс имён кластеров-бэкендов Gateway
BACKEND = f'envoy_cluster_name=~"{GW}$backend"'


def color_series(panel, mapping, by="name"):
    """Фиксированные цвета серий (только для статусов): mapping {имя_серии_или_refId: цвет}."""
    for key, color in mapping.items():
        m = {"id": "byName" if by == "name" else "byFrameRefID", "options": key}
        panel["fieldConfig"]["overrides"] = [o for o in panel["fieldConfig"]["overrides"] if o["matcher"] != m]
        panel["fieldConfig"]["overrides"].append(
            {"matcher": m, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": color}}]})
    return panel


# =============================================================== 1. Cilium: обзор
node = var_query("node", "Нода", "label_values(cilium_endpoint, node)")
d = Dash("Cilium: обзор", "cilium-overview", tags=["network", "cilium"], variables=[node],
         description="Сеть кластера: агенты Cilium на трёх нодах, endpoints, дропы, политики, BPF-карты и Hubble. "
                     "Входной шлюз (Envoy) — на дашборде «Входной шлюз (Gateway)».")

d.row("Сводка")
d.add(stat("Агенты Cilium", 'sum(up{job="cilium-agent"})', unit="none", decimals=0, graph=False,
           thresholds=inv_steps((2, WARN), (3, GOOD)),
           description="Сколько агентов Cilium отвечает на сбор метрик. Должно быть 3 (m, n3, nas). "
                       "Меньше — на ноде нет сети подов или политик."), w=4, h=4)
d.add(stat("Envoy (шлюз)", 'sum(up{job="cilium-envoy"})', unit="none", decimals=0, graph=False,
           thresholds=inv_steps((2, WARN), (3, GOOD)),
           description="Сколько экземпляров cilium-envoy отвечает. Должно быть 3. Envoy обслуживает Gateway API — "
                       "без него не открываются веб-панели и GitLab снаружи."), w=4, h=4)
d.add(stat("Operator", 'max(up{job="cilium-operator"})', unit="none", graph=False, mappings=up_down_map(),
           thresholds=steps((1, GOOD), base=CRIT),
           description="Cilium operator: IPAM, сборка мусора identity, LoadBalancer IPAM. Если DOWN — "
                       "существующая сеть работает, но новые Service/identity обрабатываться не будут."), w=4, h=4)
d.add(stat("Endpoints не ready",
           'sum(cilium_endpoint_state{node=~"$node",endpoint_state=~"waiting-for-identity|waiting-to-regenerate|regenerating|disconnecting|invalid"})',
           unit="none", decimals=0, thresholds=steps((1, WARN), (5, CRIT)),
           description="Endpoints (поды) в состояниях не-ready: ждут identity, пересборки или отключаются. "
                       "Единицы на секунды — норма при смене подов, устойчивое число > 0 — проблема. "
                       "Состояние restoring не считается: метрика залипает в 1 на каждой ноде."), w=4, h=4)
d.add(stat("Дропы пакетов", 'sum(rate(cilium_drop_count_total{node=~"$node"}[$__rate_interval]))', unit="pps",
           decimals=2, thresholds=steps((2, WARN), (5, CRIT)),
           description="Сколько пакетов в секунду Cilium отбрасывает (все причины). Норма в этом кластере — 0,2…1,5/с "
                       "(в основном ICMPv6 и Policy denied). Устойчиво выше 5/с — разбираться по причинам ниже."), w=4, h=4)
d.add(stat("BPF-карты, максимум", 'max(cilium_bpf_map_pressure{node=~"$node"})', unit="percentunit", decimals=1,
           thresholds=steps((0.7, WARN), (0.9, CRIT)),
           description="Самая заполненная BPF-карта на любой ноде (conntrack, NAT, ipcache…). Норма < 10 %. "
                       "Выше 90 % — новые соединения начнут отбрасываться."), w=4, h=4)

d.row("Endpoints, identity и политики")
d.add(timeseries("Endpoints ready по нодам", [('sum by (node)(cilium_endpoint_state{node=~"$node",endpoint_state="ready"})', "{{node}}")],
                 unit="none", decimals=0, colors=False, legend="table", calcs=["lastNotNull", "min", "max"],
                 description="Готовые endpoints (поды с сетью) на каждой ноде. Резкое падение — перезапуск агента или ноды."),
      w=8, h=7)
d.add(timeseries("Identity по нодам", [('sum by (node)(cilium_identity{node=~"$node"})', "{{node}}")], unit="none", decimals=0,
                 colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Security-identity, известные агенту (reserved + cluster_local). Растёт с числом уникальных наборов "
                             "меток подов; скачки вверх — массовые пересоздания."), w=8, h=7)
d.add(color_series(
    timeseries("Импорт политик: успех и ошибки",
               [('sum(increase(cilium_policy_change_total{node=~"$node",outcome="success"}[$__rate_interval]))', "успешно"),
                ('sum(increase(cilium_policy_change_total{node=~"$node",outcome="fail"}[$__rate_interval]))', "ошибки")],
               unit="none", decimals=0,
               description="Применение и удаление сетевых политик (CiliumNetworkPolicy и др.) на агентах. "
                           "Любая ошибка (красная линия) — политика не загрузилась, трафик может идти не так, как задумано."),
    {"B": CRIT}, by="ref"), w=8, h=7)

d.row("Трафик и дропы")
d.add(timeseries("Форвард пакетов", [('sum by (node)(rate(cilium_forward_count_total{node=~"$node"}[$__rate_interval]))', "{{node}}")],
                 unit="pps", decimals=0, colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Пакетов в секунду, пропущенных датапутем Cilium, по нодам."), w=8, h=8)
d.add(timeseries("Дропы по причинам", [('sum by (reason)(rate(cilium_drop_count_total{node=~"$node"}[$__rate_interval]))', "{{reason}}")],
                 unit="pps", decimals=2, colors=False, stack=True, legend="table", calcs=["lastNotNull", "max"],
                 description="Отброшенные пакеты по причине. «Policy denied» — сработала сетевая политика (ожидаемо для закрытых портов), "
                             "«Invalid source ip» и «Unknown L3 target» — шум IPv6/ICMP, «CT: Unknown L4 protocol» и «Invalid packet» — "
                             "странный трафик. Резкий рост любой причины — повод посмотреть Hubble."), w=8, h=8)
d.add(bargauge("Дропы за период: топ причин",
               'topk(8, sum by (reason,direction)(increase(cilium_drop_count_total{node=~"$node"}[$__range])))',
               unit="short", decimals=0, legend="{{reason}} ({{direction}})",
               description="Сколько пакетов отброшено за выбранный период, по причине и направлению. Показывает, что именно дропается больше всего."),
      w=8, h=8)

d.row("Агент и BPF")
d.add(timeseries("Латентность API агента, p99",
                 [('histogram_quantile(0.99, sum by (le,node)(rate(cilium_agent_api_process_time_seconds_bucket{node=~"$node"}[$__rate_interval])))', "{{node}}")],
                 unit="s", decimals=3, colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="99-й перцентиль времени обработки запросов к API агента (создание endpoint, статус и т.д.). "
                             "Норма — единицы миллисекунд; секунды — агент перегружен (m тесный по CPU)."), w=8, h=7)
d.add(timeseries("Связность и контроллеры",
                 [('sum(cilium_controllers_failing{node=~"$node"})', "падающие контроллеры"),
                  ('max(cilium_unreachable_nodes{node=~"$node"})', "недоступные узлы (макс. по агентам)"),
                  ('max(cilium_unreachable_health_endpoints{node=~"$node"})', "недоступные health-endpoints")],
                 unit="none", decimals=0, legend="table", calcs=["lastNotNull", "max"],
                 description="Падающие внутренние контроллеры агента — должно быть 0. Недоступные узлы: агент m всегда считает "
                             "недоступным nas (его LAN-адрес 192.0.2.10 снаружи не виден), поэтому 1 — норма; 2 и больше — реальная проблема."),
      w=8, h=7)
d.add(bargauge("BPF-карты: топ заполненности",
               'topk(8, cilium_bpf_map_pressure{node=~"$node"})', unit="percentunit", decimals=1, minv=0, maxv=1,
               legend="{{node}} / {{map_name}}", thresholds=steps((0.7, WARN), (0.9, CRIT)),
               description="Заполненность самых загруженных BPF-карт (доля от ёмкости). Норма < 10 %. Выше 70 % — пора расширять "
                           "лимиты, выше 90 % — алерт, новые соединения будут отбрасываться."), w=8, h=7)

d.row("Hubble")
d.add(timeseries("Потоки Hubble по нодам", [('sum by (node)(rate(hubble_flows_processed_total{node=~"$node"}[$__rate_interval]))', "{{node}}")],
                 unit="ops", decimals=0, colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Сколько сетевых потоков в секунду обрабатывает Hubble на каждой ноде (подмножество событий датапута)."),
      w=8, h=7)
d.add(timeseries("Hubble: дропы по причине и протоколу",
                 [('sum by (reason,protocol)(rate(hubble_drop_total{node=~"$node"}[$__rate_interval]))', "{{reason}} / {{protocol}}")],
                 unit="ops", decimals=2, colors=False, stack=True, legend="table", calcs=["lastNotNull", "max"],
                 description="Дропы, увиденные Hubble, с протоколом. В кластере в основном ICMPv6 (POLICY_DENIED, INVALID_SOURCE_IP) — "
                             "служебный IPv6-трафик; TCP POLICY_DENIED — попытки подключиться к закрытым портам."), w=8, h=7)
d.add(timeseries("DNS, HTTP (L7) и потери Hubble",
                 [('sum(rate(hubble_port_distribution_total{node=~"$node",port="53"}[$__rate_interval]))', "DNS-пакеты (порт 53)"),
                  ('sum(rate(hubble_flows_processed_total{node=~"$node",type="L7",subtype="HTTP"}[$__rate_interval]))', "HTTP L7-потоки"),
                  ('sum(rate(hubble_lost_events_total{node=~"$node"}[$__rate_interval]))', "потерянные события Hubble")],
                 unit="ops", decimals=2, legend="table", calcs=["lastNotNull", "max"],
                 description="DNS-пакеты на порт 53 (оценка нагрузки на CoreDNS), HTTP-запросы, которые видит L7-прокси, и события, "
                             "потерянные кольцевым буфером Hubble. Постоянные ~0,2/с потерь на каждой ноде — буфер Hubble мал для "
                             "потока; на работу сети это не влияет, только на полноту Hubble UI."), w=8, h=7)

# =============================================================== 2. Входной шлюз (Gateway)
backend = var_query("backend", "Бэкенд",
                    f'label_values(envoy_cluster_upstream_rq_total{{envoy_cluster_name=~"{GW}.*"}}, envoy_cluster_name)',
                    regex=f"/{GW.replace('/', chr(92) + '/')}(.*)/")
g = Dash("Входной шлюз (Gateway)", "cilium-gateway", tags=["network", "cilium", "gateway"], variables=[backend],
         description="Gateway API на Cilium Envoy: запросы, коды ответов, задержки, соединения и TLS. "
                     "HTTPS = листенер listener-secure, HTTP = listener-insecure (редирект на HTTPS).")

g.row("Сводка")
g.add(stat("Запросов/с", f'sum(rate(envoy_http_downstream_rq_total{{{ENVOY_LST}}}[$__rate_interval]))', unit="reqps", decimals=2,
           description="Всего запросов в секунду на листенеры шлюза (HTTPS + HTTP) по всем нодам."), w=4, h=4)
g.add(stat("Ошибки 5xx",
           f'sum(rate(envoy_http_downstream_rq_xx{{{ENVOY_LST},envoy_response_code_class="5"}}[$__rate_interval]))'
           f' / sum(rate(envoy_http_downstream_rq_xx{{{ENVOY_LST}}}[$__rate_interval]))',
           unit="percentunit", decimals=2, thresholds=steps((0.01, WARN), (0.05, CRIT)),
           description="Доля ответов 5xx от всех ответов шлюза. Норма ~0 %. Выше 5 % — бэкенд (или сам Envoy) не справляется."),
      w=4, h=4)
g.add(stat("Клиентские 4xx",
           f'sum(rate(envoy_http_downstream_rq_xx{{{ENVOY_LST},envoy_response_code_class="4"}}[$__rate_interval]))'
           f' / sum(rate(envoy_http_downstream_rq_xx{{{ENVOY_LST}}}[$__rate_interval]))',
           unit="percentunit", decimals=1, thresholds=steps((0.15, WARN), (0.4, CRIT)),
           description="Доля ответов 4xx (401/403/404 …). Обычно несколько процентов — боты и неавторизованные заходы на панели "
                       "за SSO. Резкий рост — сканирование или сломанная авторизация."), w=4, h=4)
g.add(stat("Задержка HTTPS, p95",
           'histogram_quantile(0.95, sum by (le)(rate(envoy_http_downstream_rq_time_bucket{envoy_http_conn_manager_prefix="listener-secure"}[$__rate_interval])))',
           unit="ms", decimals=0, thresholds=steps((500, WARN), (2000, CRIT)),
           description="95-й перцентиль полного времени запроса на HTTPS-листенере (от первого байта до ответа). "
                       "Норма — десятки мс; секунды — тормозит бэкенд."), w=4, h=4)
g.add(stat("Активные соединения", f'sum(envoy_http_downstream_cx_active{{{ENVOY_LST}}})', unit="none", decimals=0,
           description="Открытые клиентские соединения к шлюзу (HTTPS + HTTP), все ноды."), w=4, h=4)
g.add(stat("Сертификат в Envoy, дней", 'min(envoy_server_days_until_first_cert_expiring)', unit="d", decimals=0, graph=False,
           thresholds=inv_steps((7, WARN), (14, GOOD)),
           description="Сколько дней до истечения самого скорого TLS-сертификата, который Envoy реально отдаёт клиентам "
                       "(секреты cilium-secrets). cert-manager обновляет за 30 дней; если здесь < 14 — обновлённый "
                       "сертификат не дошёл до шлюза."), w=4, h=4)

g.row("Трафик")
g.add(timeseries("Запросы: HTTPS и HTTP",
                 [('sum(rate(envoy_http_downstream_rq_total{envoy_http_conn_manager_prefix="listener-secure"}[$__rate_interval]))', "HTTPS"),
                  ('sum(rate(envoy_http_downstream_rq_total{envoy_http_conn_manager_prefix="listener-insecure"}[$__rate_interval]))', "HTTP (редирект)")],
                 unit="reqps", decimals=2, legend="table", calcs=["lastNotNull", "mean", "max"],
                 description="Запросы в секунду на защищённый и открытый листенеры. HTTP почти целиком отвечает редиректом 301 на HTTPS."),
      w=8, h=8)
g.add(color_series(
    timeseries("Коды ответов",
               [('sum by (envoy_response_code_class)(rate(envoy_http_downstream_rq_xx{' + ENVOY_LST + '}[$__rate_interval]))', "{{envoy_response_code_class}}xx")],
               unit="reqps", decimals=2, colors=False, stack=True, legend="table", calcs=["lastNotNull", "mean", "max"],
               description="Ответы шлюза по классам кодов. 2xx — успех, 3xx — редиректы (HTTP→HTTPS, SSO), 4xx — ошибки клиента, "
                           "5xx — ошибки сервера (красный; должно быть почти пусто)."),
    {"2xx": GOOD, "3xx": NEUTRAL, "4xx": WARN, "5xx": CRIT}), w=8, h=8)
g.add(timeseries("Запросы по бэкендам",
                 [(f'sum by (backend)(label_replace(rate(envoy_cluster_upstream_rq_total{{{BACKEND}}}[$__rate_interval]), '
                   f'"backend", "$1", "envoy_cluster_name", ".*/(.*)"))', "{{backend}}")],
                 unit="reqps", decimals=2, colors=False, stack=True, legend="table", calcs=["mean", "max"],
                 description="Запросы в секунду к каждому бэкенду Gateway (namespace_сервис_порт). GitLab (…gitlab_80) обычно "
                             "самый нагруженный, панели за oauth2-proxy — по несколько запросов в минуту."), w=8, h=8)

g.row("Ошибки и задержки")
g.add(timeseries("5xx по бэкендам",
                 [(f'sum by (backend)(label_replace(sum by (envoy_cluster_name)(rate(envoy_cluster_upstream_rq_xx{{{BACKEND},envoy_response_code_class="5"}}[$__rate_interval])), '
                   f'"backend", "$1", "envoy_cluster_name", ".*/(.*)"))', "{{backend}}")],
                 unit="reqps", decimals=3, colors=False, stack=True, legend="table", calcs=["max", "lastNotNull"],
                 description="Ответы 5xx от бэкендов в секунду. Пики — перезапуск или перегрузка бэкенда (например, Stalwart/GitLab при "
                             "обновлении ноды). Устойчивая линия — бэкенд болен."), w=8, h=8)
g.add(timeseries("Задержка HTTPS: p50 / p95 / p99",
                 [('histogram_quantile(0.50, sum by (le)(rate(envoy_http_downstream_rq_time_bucket{envoy_http_conn_manager_prefix="listener-secure"}[$__rate_interval])))', "p50"),
                  ('histogram_quantile(0.95, sum by (le)(rate(envoy_http_downstream_rq_time_bucket{envoy_http_conn_manager_prefix="listener-secure"}[$__rate_interval])))', "p95"),
                  ('histogram_quantile(0.99, sum by (le)(rate(envoy_http_downstream_rq_time_bucket{envoy_http_conn_manager_prefix="listener-secure"}[$__rate_interval])))', "p99")],
                 unit="ms", decimals=0, legend="table", calcs=["lastNotNull", "max"],
                 description="Полное время обработки запроса на HTTPS-листенере. Хвост p99 раздувают долгие запросы (загрузки файлов, "
                             "WebSocket) — смотреть на p50/p95."), w=8, h=8)
g.add(bargauge("Задержка по бэкендам, p95",
               f'histogram_quantile(0.95, sum by (le,backend)(label_replace(rate(envoy_cluster_upstream_rq_time_bucket{{{BACKEND}}}[$__range]), '
               f'"backend", "$1", "envoy_cluster_name", ".*/(.*)")))',
               unit="ms", decimals=0, legend="{{backend}}", thresholds=steps((500, WARN), (2000, CRIT)), minv=0,
               description="95-й перцентиль времени ответа каждого бэкенда за выбранный период. Бэкенды с SSO-прокси и GitLab "
                           "медленнее (десятки–сотни мс); секунды — повод смотреть сам сервис."), w=8, h=8)

g.row("Соединения и TLS")
g.add(timeseries("Активные соединения по нодам",
                 [(f'sum by (node)(envoy_http_downstream_cx_active{{{ENVOY_LST}}})', "{{node}}")],
                 unit="none", decimals=0, colors=False, legend="table", calcs=["lastNotNull", "max"],
                 description="Клиентские соединения к Envoy на каждой ноде. Gateway принимает трафик на нодах, куда смотрит DNS "
                             "(в основном n3 и m)."), w=8, h=7)
g.add(timeseries("Новые соединения и TLS",
                 [('sum(rate(envoy_http_downstream_cx_total{envoy_http_conn_manager_prefix="listener-secure"}[$__rate_interval]))', "новые HTTPS-соединения"),
                  ('sum(rate(envoy_listener_ssl_handshake[$__rate_interval]))', "TLS-рукопожатия"),
                  ('sum(rate(envoy_listener_ssl_connection_error[$__rate_interval]))', "ошибки TLS")],
                 unit="ops", decimals=2, legend="table", calcs=["lastNotNull", "max"],
                 description="Скорость новых соединений и TLS-рукопожатий; ошибки TLS — клиенты, оборвавшие рукопожатие "
                             "(сканеры, старые клиенты). Всплески ошибок вместе с ростом 5xx — проблема сертификата."), w=8, h=7)
g.add(timeseries("Проблемы до бэкендов",
                 [(f'sum(rate(envoy_cluster_upstream_cx_connect_fail{{{BACKEND}}}[$__rate_interval]))', "ошибки подключения"),
                  (f'sum(rate(envoy_cluster_upstream_rq_timeout{{{BACKEND}}}[$__rate_interval]))', "таймауты"),
                  ('sum(rate(envoy_http_no_route[$__rate_interval]))', "нет маршрута")],
                 unit="ops", decimals=3, legend="table", calcs=["lastNotNull", "max"],
                 description="События, которых в норме нет: Envoy не смог соединиться с бэкендом, запрос ушёл в таймаут, "
                             "или хост не сопоставлен ни с одним маршрутом (опечатка в DNS/HTTPRoute). Ноль — хорошо."), w=8, h=7)

g.row("Бэкенды")
g.add(table("Бэкенды шлюза",
            [(f'sum by (backend)(label_replace(rate(envoy_cluster_upstream_rq_total{{{BACKEND}}}[$__rate_interval]), "backend", "$1", "envoy_cluster_name", ".*/(.*)"))', ""),
             (f'sum by (backend)(label_replace(rate(envoy_cluster_upstream_rq_xx{{{BACKEND},envoy_response_code_class="5"}}[$__rate_interval]), "backend", "$1", "envoy_cluster_name", ".*/(.*)"))', ""),
             (f'sum by (backend)(label_replace(rate(envoy_cluster_upstream_rq_xx{{{BACKEND},envoy_response_code_class="4"}}[$__rate_interval]), "backend", "$1", "envoy_cluster_name", ".*/(.*)"))', ""),
             (f'histogram_quantile(0.95, sum by (le,backend)(label_replace(rate(envoy_cluster_upstream_rq_time_bucket{{{BACKEND}}}[$__rate_interval]), "backend", "$1", "envoy_cluster_name", ".*/(.*)")))', "")],
            description="Сводка по бэкендам Gateway: запросы, ошибки 5xx и 4xx в секунду, задержка p95. Пустые ячейки — за период не было запросов.",
            rename={"backend": "Бэкенд", "Value #A": "Запросов/с", "Value #B": "5xx/с", "Value #C": "4xx/с", "Value #D": "p95, мс"},
            sort_by="Запросов/с", desc=True,
            overrides=[
                {"matcher": {"id": "byName", "options": "Запросов/с"}, "properties": [{"id": "unit", "value": "reqps"}, {"id": "decimals", "value": 3}]},
                {"matcher": {"id": "byName", "options": "5xx/с"}, "properties": [{"id": "unit", "value": "reqps"}, {"id": "decimals", "value": 3},
                                                                                {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                                                                                {"id": "thresholds", "value": steps((0.001, WARN), (0.1, CRIT))}]},
                {"matcher": {"id": "byName", "options": "4xx/с"}, "properties": [{"id": "unit", "value": "reqps"}, {"id": "decimals", "value": 3}]},
                {"matcher": {"id": "byName", "options": "p95, мс"}, "properties": [{"id": "unit", "value": "ms"}, {"id": "decimals", "value": 0},
                                                                                  {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                                                                                  {"id": "thresholds", "value": steps((500, WARN), (2000, CRIT))}]},
            ]), w=24, h=8)

write_yaml(os.path.join(HERE, "dashboards.yaml"), [d.manifest(NS, FOLDER), g.manifest(NS, FOLDER)],
           header="Дашборды Grafana для Cilium (обзор и входной шлюз Gateway).\n"
                  "Сгенерировано kube/cilium/dashboards.py — НЕ ПРАВИТЬ РУКАМИ, править генератор и запускать заново.\n"
                  "Применяет apps/monitoring/dashboards.sh (namespace kube-system, папка Grafana f-network).")

# =============================================================== алерты
ENDPOINT_BAD = "waiting-for-identity|waiting-to-regenerate|regenerating|disconnecting|invalid"
rules = [
    alert("cilium-agent-down", "Cilium: агент недоступен",
          'up{job="cilium-agent"} == 0 or absent(up{job="cilium-agent"})', "5m", "critical",
          "Cilium: агент на ноде {{ $labels.node }} не отвечает",
          "Метрики агента Cilium не собираются 5+ минут: агент упал, нода недоступна или под перезапускается. Без агента у подов "
          "на ноде нет сети и политик. Проверить: kubectl -n kube-system get pods -l k8s-app=cilium -o wide; "
          "kubectl -n kube-system logs <pod> -c cilium-agent. Нода nas/n3 могла просто перезагружаться планово."),
    alert("cilium-ds-not-ready", "Cilium: под агента/Envoy не Ready",
          'kube_daemonset_status_desired_number_scheduled{exported_namespace="kube-system",daemonset=~"cilium|cilium-envoy"} '
          '- on(daemonset) kube_daemonset_status_number_ready{exported_namespace="kube-system",daemonset=~"cilium|cilium-envoy"} > 0',
          "5m", "critical",
          "Cilium: DaemonSet {{ $labels.daemonset }} — не все поды Ready",
          "Один или несколько подов DaemonSet не проходят readiness. Для cilium это сеть ноды, для cilium-envoy — входной шлюз. "
          "Проверить: kubectl -n kube-system get pods -l 'k8s-app in (cilium,cilium-envoy)' -o wide; kubectl -n kube-system describe pod <имя>."),
    alert("cilium-envoy-down", "Cilium: Envoy недоступен",
          'up{job="cilium-envoy"} == 0 or absent(up{job="cilium-envoy"})', "5m", "critical",
          "Cilium: Envoy на ноде {{ $labels.node }} не отвечает",
          "cilium-envoy на ноде недоступен 5+ минут. Через него идёт весь входящий трафик Gateway (веб-панели, GitLab, почтовые админки): "
          "сайты на этой ноде не откроются. Проверить: kubectl -n kube-system get pods -l k8s-app=cilium-envoy -o wide; "
          "kubectl -n kube-system logs <pod>."),
    alert("cilium-operator-down", "Cilium: operator недоступен",
          'up{job="cilium-operator"} == 0 or absent(up{job="cilium-operator"})', "10m", "warning",
          "Cilium: operator недоступен",
          "Operator не отвечает 10+ минут. Работающая сеть не ломается, но не выдаются адреса LoadBalancer IPAM, не чистятся identity "
          "и не обновляются Gateway/Ingress ресурсы. Проверить: kubectl -n kube-system get deploy cilium-operator; kubectl -n kube-system logs deploy/cilium-operator."),
    alert("cilium-endpoints-not-ready", "Cilium: endpoints не ready",
          f'sum by (node)(cilium_endpoint_state{{endpoint_state=~"{ENDPOINT_BAD}"}}) > 0', "15m", "warning",
          "Cilium: на ноде {{ $labels.node }} endpoints не ready уже 15+ минут",
          "Есть endpoints, застрявшие в ожидании identity / регенерации / отключения. Обычно это под со сломанной сетью. "
          "Посмотреть: kubectl -n kube-system exec <cilium-под ноды> -c cilium-agent -- cilium-dbg endpoint list | grep -v ready. "
          "Помогает пересоздание проблемного пода; если на ноде таких много — рестарт агента cilium. (Состояние restoring не учитывается: метрика залипает.)"),
    alert("cilium-drops-spike", "Cilium: всплеск дропов",
          'sum by (node)(rate(cilium_drop_count_total[10m])) > 5', "15m", "warning",
          "Cilium: на ноде {{ $labels.node }} устойчиво много дропов пакетов (> 5/с)",
          "Норма в кластере — до 1,5 дропов/с (ICMPv6 и Policy denied). Больше 5/с дольше 15 минут: смотреть причину на дашборде «Cilium: обзор» "
          "(панель «Дропы по причинам») и в Hubble (https://hubble.example.com): Policy denied — недавно добавленная политика закрыла нужный трафик; "
          "CT/Invalid — проблема сети/MTU."),
    alert("cilium-bpf-map-pressure", "Cilium: BPF-карта заполнена > 90%",
          'cilium_bpf_map_pressure > 0.9', "10m", "critical",
          "Cilium: BPF-карта {{ $labels.map_name }} на ноде {{ $labels.node }} заполнена > 90 %",
          "Карта почти полна — новые соединения/записи начнут отбрасываться. Для ct_*/nat: возможна атака или утечка соединений "
          "(смотреть Hubble на источник); для ipcache/lb — слишком много сервисов/подов. Увеличить лимит в kube/cilium/values.yaml "
          "(bpf.ctTcpMax / bpf.mapDynamicSizeRatio) и перезапустить агент (Cilium читает настройки только при старте)."),
    alert("cilium-policy-import-errors", "Cilium: ошибки импорта политик",
          'sum by (node)(increase(cilium_policy_change_total{outcome="fail"}[15m])) > 0', "5m", "warning",
          "Cilium: на ноде {{ $labels.node }} не применяются сетевые политики",
          "Агент не смог загрузить или удалить политику (outcome=fail). Трафик может идти не по задуманным правилам. Проверить: "
          "kubectl get ciliumnetworkpolicies,ciliumclusterwidenetworkpolicies -A; kubectl -n kube-system logs <cilium-под ноды> -c cilium-agent | grep -i policy."),
    alert("cilium-controllers-failing", "Cilium: падающие контроллеры агента",
          'cilium_controllers_failing > 0', "15m", "warning",
          "Cilium: на ноде {{ $labels.node }} падают внутренние контроллеры",
          "Внутренний контроллер агента (синхронизация с API, GC, регенерация) стабильно завершается ошибкой. Посмотреть список: "
          "kubectl -n kube-system exec <cilium-под ноды> -c cilium-agent -- cilium-dbg status --all-controllers | grep -iv ok. "
          "Если ошибка связана с apiserver — проверить control plane на m."),
    alert("cilium-envoy-cert-expiring", "Envoy: сертификат в шлюзе скоро истечёт",
          'envoy_server_days_until_first_cert_expiring < 7', "1h", "critical",
          "Envoy на ноде {{ $labels.node }} отдаёт TLS-сертификат, который истекает меньше чем через 7 дней",
          "cert-manager обязан продлевать сертификаты за 30 дней, значит обновлённый сертификат не дошёл до шлюза (или продление сломано). "
          "Проверить: kubectl get certificate -A; kubectl -n gateway describe certificate <имя>; секреты в ns cilium-secrets "
          "(kubectl -n cilium-secrets get secrets); при необходимости рестарт cilium-envoy на ноде. См. также алерты cert-manager."),
]
write_yaml(os.path.join(HERE, "alerts.yaml"), [rule_group_manifest("cilium", NS, FOLDER, rules)],
           header="Алерты Grafana для Cilium (агенты, operator, Envoy шлюза, дропы, BPF-карты, политики).\n"
                  "Сгенерировано kube/cilium/dashboards.py — НЕ ПРАВИТЬ РУКАМИ. Доставка — корневая политика (Telegram).")
