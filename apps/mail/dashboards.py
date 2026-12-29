#!/usr/bin/env python3
"""Генератор дашбордов и алертов Grafana для почты (Stalwart, нода m). Пишет dashboards.yaml и alerts.yaml рядом.
Запуск: python3 -I apps/mail/dashboards.py   (правила оформления — apps/monitoring/dashgen/README.md)

Источники: метрики Stalwart (job mail/stalwart, PodMonitor apps/mail/podmonitor.yaml), blackbox-пробы (apps/monitoring/probes.yaml),
cAdvisor/kube-state, cert-manager и метрики CloudNativePG (stalwart-db).
Особенность Stalwart: все метрики — счётчики с момента старта пода, а гейджа «размер очереди» нет, поэтому очередь и ошибки
показываются через приращения за окно (increase за 1–2 ч): они переживают перезапуск пода (resets учитывает VictoriaMetrics).
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../monitoring/dashgen"))
from dash import *  # noqa: E402,F401,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS = "mail"
FOLDER = "f-mail"
J = 'job="mail/stalwart"'
# Почтовые пробы снаружи (blackbox на n3): TCP-порты и HTTPS-панели. «.» в regex заменён классом, чтобы не плодить обратные косые.
PROBES = 'instance=~"mail[.]homelab[.]tv:(143|465|587)|https://(m|mailadmin)[.]homelab[.]tv/"'
MAIL_PROBES_SUCCESS = f"probe_success{{{PROBES}}}"
SW_POD = 'exported_pod=~"stalwart-[a-z0-9]{8,10}-[a-z0-9]{5}"'
GIB = 1073741824


def inc(metric, window="1h", extra=""):
    """Сумма приращения счётчика Stalwart за окно (без меток: единственный под)."""
    return f'sum(increase(stalwart_{metric}_total{{{J}{extra}}}[{window}]))'


def named(label, text, expr):
    """Серия с фиксированным именем для bargauge: объединение запросов через `or`."""
    return f'label_replace({expr}, "k", "{text}", "", "")'


# =========================================================== Дашборд 1: обзор
d = Dash("Почта (Stalwart)", "mail-stalwart", tags=["mail", "stalwart"],
         description="Stalwart на ноде m: доступность, доставка и очередь, соединения, доступность снаружи, ресурсы. "
                     "Безопасность и хранилище — на дашборде «Почта: безопасность и хранилище».")

d.row("Сводка")
d.add(stat("Stalwart", f'max(up{{{J}}})', unit="none", mappings=up_down_map(), thresholds=steps((1, GOOD), base=CRIT),
           description="Отвечает ли Stalwart на сбор метрик (/metrics/prometheus). DOWN — почта, вероятно, недоступна: смотреть "
                       "`kubectl -n mail get pod,events`.", color_mode="background", graph=False, text_size=28), w=4, h=4)
d.add(stat("Аптайм пода", f'time() - max(kube_pod_start_time{{exported_namespace="mail", {SW_POD}}})', unit="s", decimals=1,
           thresholds=inv_steps((600, WARN), (3600, GOOD)), graph=False,
           description="Сколько работает текущий под Stalwart. Меньше часа — недавно перезапускался (счётчики метрик обнулились). "
                       "Частые перезапуски — смотреть `kubectl -n mail describe pod`, нагрузку на ноду m."), w=4, h=4)
d.add(stat("Повторы доставки (1 ч)", inc("queue_rescheduled"), unit="short", decimals=0,
           thresholds=steps((4, WARN), (8, CRIT)),
           description="Сколько раз за последний час письмо вернулось в очередь на повторную отправку (получатель недоступен, "
                       "временный отказ, ошибка TLS). В норме 0–2 в час; 8 и больше — письма застревают."), w=4, h=4)
d.add(stat("Неудачных входов (1 ч)", inc("auth_failed"), unit="short", decimals=0, thresholds=steps((100, WARN), (250, CRIT)),
           description="Неудачные попытки аутентификации (SMTP/IMAP/HTTP) за час. Обычный фон интернета — до нескольких десятков; "
                       "сотни — подбор паролей (Stalwart банит адреса сам, см. дашборд безопасности)."), w=4, h=4)
d.add(stat("Активные соединения", f'sum({{{J},__name__=~"stalwart_(smtp|imap|http|pop3)_active_connections"}})', unit="short",
           decimals=0, description="Сейчас открытых соединений SMTP+IMAP+HTTP/JMAP+POP3. Почтовые клиенты держат IMAP IDLE, "
                                   "поэтому 2–10 — норма. Резкий рост — наплыв ботов."), w=4, h=4)
d.add(stat("Доступно снаружи", f'min({MAIL_PROBES_SUCCESS})', unit="none", mappings=up_down_map("ВСЁ ОК", "ЕСТЬ СБОЙ"),
           thresholds=steps((1, GOOD), base=CRIT), color_mode="background", graph=False, text_size=24,
           description="Минимум по blackbox-пробам с n3: порты 143/465/587 на m.example.com и HTTPS m / mailadmin. Сбой — смотреть ряд "
                       "«Доступность снаружи» ниже, какая именно проба упала."), w=4, h=4)

d.row("Трафик и доставка")
d.add(timeseries("Новые соединения", [
    (f'sum(rate(stalwart_smtp_connection_start_total{{{J}}}[$__rate_interval]))', "SMTP"),
    (f'sum(rate(stalwart_imap_connection_start_total{{{J}}}[$__rate_interval]))', "IMAP"),
    (f'sum(rate(stalwart_http_connection_start_total{{{J}}}[$__rate_interval]))', "HTTP/JMAP")],
    unit="ops", decimals=2, fill=18,
    description="Соединений в секунду по протоколам. Нормальный фон: SMTP 0.05–0.2/с (внешние серверы и боты), IMAP 0.1–0.2/с. "
                "Всплеск SMTP без роста принятых писем — сканирование."), w=8, h=8)
d.add(timeseries("Исходящая доставка (в час)", [
    (inc("delivery_attempt_start"), "попыток"),
    (inc("delivery_delivered"), "доставлено"),
    (inc("queue_rescheduled"), "повторов"),
    (inc("delivery_dsn_perm_fail"), "постоянных отказов")],
    unit="short", decimals=0, fill=14,
    description="Скользящая сумма за час: попытки доставки, успешные доставки, возвраты в очередь на повтор и постоянные отказы "
                "(отправителю ушёл отчёт о недоставке). Повторов заметно больше доставок — получатель/сеть/TLS проблемные."), w=8, h=8)
d.add(timeseries("Очередь: приток и завершение (в час)", [
    (f'sum(increase(stalwart_queue_message_queued_total{{{J}}}[1h]) + increase(stalwart_queue_report_queued_total{{{J}}}[1h]))', "поставлено в очередь"),
    (inc("delivery_completed"), "завершено")],
    unit="short", decimals=0, fill=14,
    description="Сколько писем и отчётов (DMARC) попало в очередь отправки за час и сколько доставка завершила (успех или финальный "
                "отказ). У Stalwart нет метрики размера очереди; если «поставлено» долго превышает «завершено» — очередь растёт."), w=8, h=8)

d.row("Доступность снаружи")
d.add(state_timeline("Пробы почтовых сервисов", [(MAIL_PROBES_SUCCESS, "{{instance}}")],
                     description="Blackbox с ноды n3: TCP-порты 143/465/587 (IMAP, SMTPS, submission) и HTTPS m.example.com, mailadmin. "
                                 "Красное — проба не прошла. Порты 25 и 993 не проверяются: из пода Cilium подменяет адрес."), w=8, h=7)
d.add(timeseries("Время ответа проб", [(f'probe_duration_seconds{{{PROBES}}}', "{{instance}}")], unit="s", decimals=2,
                 colors=False, legend="table", calcs=["lastNotNull", "max"], fill=8,
                 description="Время выполнения проб: TCP-подключение — десятки миллисекунд, HTTPS и IMAP-баннер — до 0.5 с. "
                             "Устойчиво больше секунды — перегрузка m или канала."), w=8, h=7)
d.add(bargauge("Срок TLS-сертификатов", 'certmanager_certificate_expiration_timestamp_seconds{name=~"stalwart-tls|m-example-com|mail-example-com|mailadmin-example-com"} - time()',
               unit="s", legend="{{name}}", thresholds=inv_steps((14 * 86400, WARN), (30 * 86400, GOOD)), minv=0, maxv=90 * 86400,
               description="Сколько осталось до окончания сертификатов Let's Encrypt (cert-manager): `stalwart-tls` — для SMTP/IMAP, "
                           "остальные — веб. Обновляются автоматически за 30 дней; меньше 14 дней — обновление сломано."), w=8, h=7)

d.row("Ресурсы")
d.add(timeseries("CPU (ядер)", [
    ('sum(rate(container_cpu_usage_seconds_total{namespace="mail",container="stalwart"}[$__rate_interval]))', "Stalwart"),
    ('sum(rate(container_cpu_usage_seconds_total{namespace="mail",container="postgres"}[$__rate_interval]))', "PostgreSQL (stalwart-db)")],
    unit="short", decimals=3,
    description="Потребление CPU в ядрах. Stalwart в покое — тысячные доли ядра, под нагрузкой (приём пачки писем, антиспам) — до 0.3. "
                "Нода m общая с control plane: устойчивый рост — искать виновника."), w=8, h=7)
d.add(timeseries("Память (рабочий набор)", [
    ('sum(container_memory_working_set_bytes{namespace="mail",container="stalwart"})', "Stalwart"),
    ('sum(container_memory_working_set_bytes{namespace="mail",container="postgres"})', "PostgreSQL (stalwart-db)")],
    unit="bytes", decimals=0, thresholds=steps((int(GIB * 0.8), WARN), (GIB, CRIT)), threshold_line=True,
    description="Рабочий набор памяти. Лимит у обоих контейнеров 1 ГиБ (красная пунктирная линия); у Stalwart обычно 100–150 МиБ, "
                "у PostgreSQL до 350 МиБ. Приближение к лимиту — OOM-убийство пода."), w=8, h=7)
d.add(gauge("Диск БД Stalwart (PVC)", '100 * kubelet_volume_stats_used_bytes{namespace="mail",persistentvolumeclaim="stalwart-db-1"} '
                                      '/ kubelet_volume_stats_capacity_bytes{namespace="mail",persistentvolumeclaim="stalwart-db-1"}',
            unit="percent", thresholds=steps((70, WARN), (85, CRIT)),
            description="Заполнение тома 20 ГиБ с PostgreSQL (письма хранятся в БД). Свыше 85% — расширить том Longhorn или чистить. "
                        "Общий алерт на заполнение PVC ведёт агент мониторинга."), w=8, h=7)

# =========================================================== Дашборд 2: безопасность и хранилище
s = Dash("Почта: безопасность и хранилище", "mail-security", tags=["mail", "stalwart", "security"],
         description="Аутентификация, блокировки, спам, проверки SPF/DKIM/DMARC и хранилище Stalwart. Основной обзор — «Почта (Stalwart)».")

s.row("Сводка за сутки")
s.add(stat("Неудачных входов", inc("auth_failed", "24h"), unit="short", decimals=0, thresholds=steps((1500, WARN), (4000, CRIT)),
           graph=False, description="Неудачные попытки входа за 24 часа. Фон интернета — сотни и тысячи в сутки (боты подбирают пароли и "
                                    "упираются в баны); в несколько раз больше — целевая атака."), w=4, h=4)
s.add(stat("Успешных входов", inc("auth_success", "24h"), unit="short", decimals=0, graph=False,
           description="Успешные аутентификации (почтовые клиенты, отправка) за 24 часа. Падение до нуля при работающих клиентах — "
                       "признак проблемы со входом."), w=4, h=4)
s.add(stat("IP заблокировано", inc("security_ip_blocked", "24h"), unit="short", decimals=0, graph=False,
           description="Сколько подключений отброшено из-за блокировки адреса (бан за подбор паролей и сканирование) за 24 часа. "
                       "Сотни — обычный фон; блокировка работает."), w=4, h=4)
s.add(stat("Банов за подбор", inc("security_authentication_ban", "24h"), unit="short", decimals=0, graph=False,
           description="Срабатываний бана за повторные неудачные входы за 24 часа. Показывает, что защита от брутфорса отрабатывает."), w=4, h=4)
s.add(stat("Спам принято", inc("message_ingest_spam", "24h"), unit="short", decimals=0, graph=False,
           description="Письма, помеченные антиспамом при приёме, за 24 часа (для сравнения — «хорошие» на графике ниже)."), w=4, h=4)
s.add(stat("Почтовых ящиков", f'max(stalwart_users{{{J}}})', unit="short", decimals=0, graph=False,
           description="Число учётных записей в Stalwart (домены — три). Изменилось без вашего участия — проверить панель mailadmin."),
      w=4, h=4)

s.row("Аутентификация и атаки")
s.add(timeseries("Входы (в час)", [(inc("auth_success"), "успешные"), (inc("auth_failed"), "неудачные")], unit="short", decimals=0,
                 description="Скользящая сумма за час. Неудачные 10–50 в час — фон ботов; больше 250 за 15 минут стреляет алерт."), w=8, h=8)
s.add(timeseries("Блокировки (в час)", [
    (inc("security_ip_blocked"), "подключений отброшено"),
    (inc("security_authentication_ban"), "банов за подбор паролей"),
    (inc("security_scan_ban"), "банов за сканирование")], unit="short", decimals=0,
    description="Работа защиты Stalwart: сколько обращений отброшено по бану адреса и сколько новых банов выдано."), w=8, h=8)
s.add(timeseries("Отбито на SMTP (в час)", [
    (inc("smtp_invalid_command"), "неверная команда"),
    (inc("smtp_mailbox_does_not_exist"), "нет такого ящика"),
    (inc("smtp_rate_limit_exceeded"), "превышен лимит"),
    (inc("smtp_relay_not_allowed"), "релей запрещён")], unit="short", decimals=0,
    description="Мусорные и запрещённые SMTP-сессии. Рост «нет такого ящика» — подбор адресов; «релей запрещён» — попытки "
                "использовать сервер как открытый релей (должно быть почти ноль)."), w=8, h=8)

s.row("Спам и проверка отправителей")
s.add(timeseries("Принятые письма (в час)", [
    (inc("message_ingest_ham"), "обычные"), (inc("message_ingest_spam"), "спам"), (inc("message_ingest_duplicate"), "дубликаты")],
    unit="short", decimals=0, stack=True,
    description="Письма, принятые Stalwart, по вердикту антиспама. Доля спама заметно выше обычного — проверить DNSBL и обучение фильтра."), w=8, h=8)
s.add(bargauge("SPF / DKIM / DMARC (сутки)", " or ".join([
    named("k", "SPF успех", 'sum(increase(stalwart_smtp_spf_from_pass_total{job="mail/stalwart"}[24h]))'),
    named("k", "SPF провал", 'sum(increase(stalwart_smtp_spf_from_fail_total{job="mail/stalwart"}[24h]))'),
    named("k", "DKIM успех", 'sum(increase(stalwart_smtp_dkim_pass_total{job="mail/stalwart"}[24h]))'),
    named("k", "DKIM провал", 'sum(increase(stalwart_smtp_dkim_fail_total{job="mail/stalwart"}[24h]))'),
    named("k", "DMARC успех", 'sum(increase(stalwart_smtp_dmarc_pass_total{job="mail/stalwart"}[24h]))'),
    named("k", "DMARC провал", 'sum(increase(stalwart_smtp_dmarc_fail_total{job="mail/stalwart"}[24h]))')]),
    unit="short", legend="{{k}}", decimals=0, minv=0,
    description="Проверки писем отправителей за 24 часа. Провалы — единицы: спуфинг и мусор. Много провалов у легитимных писем "
                "(например, пересылка) — проверить DNS-записи SPF/DKIM самого домена."), w=8, h=8)
s.add(timeseries("Ошибки соединений (в час)", [
    (inc("tls_handshake_error"), "ошибки TLS-рукопожатия"), (inc("network_timeout"), "сетевые таймауты"),
    (inc("delivery_start_tls_error"), "ошибки STARTTLS при отправке")], unit="short", decimals=0,
    description="Ошибки TLS при входящих соединениях (сканеры и старые клиенты — постоянный фон), таймауты и неудачный STARTTLS "
                "при исходящей доставке (на стороне чужих серверов)."), w=8, h=8)

s.row("Хранилище (PostgreSQL stalwart-db)")
s.add(timeseries("Операции хранилища", [
    (f'sum(rate(stalwart_store_data_write_total{{{J}}}[$__rate_interval]))', "запись данных"),
    (f'sum(rate(stalwart_store_data_iterate_total{{{J}}}[$__rate_interval]))', "перебор данных"),
    (f'sum(rate(stalwart_store_blob_write_total{{{J}}}[$__rate_interval]))', "запись писем"),
    (f'sum(rate(stalwart_store_blob_read_total{{{J}}}[$__rate_interval]))', "чтение писем")], unit="ops", decimals=2,
    description="Обращения Stalwart к хранилищу в секунду: индексы/метаданные (data) и тела писем (blob). Растёт с активностью клиентов."), w=8, h=8)
s.add(timeseries("Размер БД stalwart", [('cnpg_pg_database_size_bytes{namespace="mail",datname="stalwart_v1"}', "stalwart")],
                 unit="bytes", decimals=1, legend="hidden",
                 description="Размер базы с почтой (том 20 ГиБ). Растёт со временем; резкий скачок — массовая загрузка или залипшая очередь."),
      w=8, h=8)
s.add(timeseries("Соединения с БД", [('sum by (state)(cnpg_backends_total{namespace="mail",datname="stalwart_v1"})', "{{state}}")],
                 unit="short", decimals=0, colors=False,
                 description="Подключения к PostgreSQL по состояниям: idle — пул Stalwart (около 7), active — сам экспортёр. "
                             "Десятки активных — БД не справляется."), w=8, h=8)

# =========================================================== Алерты
rules = [
    alert("mail-stalwart-down", "Stalwart недоступен",
          f'(up{{{J}}} == 0) or absent(up{{{J}}})', for_="3m", severity="critical",
          summary="Stalwart (почта) не отдаёт метрики или пропал",
          description="Метрики Stalwart не собираются 3 минуты: под упал, перезапускается или перегружена нода m. Почта, вероятно, "
                      "не работает. Что делать: `kubectl -n mail get pod,events`, `kubectl -n mail logs deploy/stalwart --tail=100`, "
                      "состояние ноды m и stalwart-db."),
    alert("mail-ports-down", "Почтовый порт недоступен снаружи",
          'probe_success{job=~"probe-tcp|probe-imap",instance=~"mail[.]homelab[.]tv:(143|465|587)"} == 0', for_="5m", severity="critical",
          summary="Порт {{ $labels.instance }} почты не отвечает (проба с n3)",
          description="Blackbox с n3 не может подключиться к порту почтового сервера 5 минут: 143 (IMAP), 465 (SMTPS) или 587 (submission). "
                      "Что делать: проверить под Stalwart, сервис stalwart-lb, hostPort/Cilium на ноде m, "
                      "затем с внешнего хоста `nc -vz m.example.com 587`. Если упала только проба — смотреть сам blackbox на n3."),
    alert("mail-queue-growing", "Очередь почты растёт",
          f'sum(increase(stalwart_queue_message_queued_total{{{J}}}[2h]) + increase(stalwart_queue_report_queued_total{{{J}}}[2h]) - increase(stalwart_delivery_completed_total{{{J}}}[2h])) > 15',
          for_="15m", severity="warning",
          summary="Очередь отправки Stalwart растёт: за 2 часа в очередь поставлено на 15+ больше, чем завершено",
          description="Письма попадают в очередь быстрее, чем уходят (нормальная разница за 2 часа — в пределах ±5). Возможные причины: "
                      "нет исходящей связности, блокировка со стороны получателей, проблемы DNS. Что делать: в панели mailadmin открыть "
                      "очередь, посмотреть причины отказов; `kubectl -n mail logs deploy/stalwart | grep -i delivery`."),
    alert("mail-delivery-retries", "Письма застревают в очереди",
          f'sum(increase(stalwart_queue_rescheduled_total{{{J}}}[1h])) >= 8', for_="10m", severity="warning",
          summary="Письма застревают: за последний час 8+ повторов доставки",
          description="За час 8 и больше возвратов в очередь на повтор (фон — до 4): письма не доходят с первой попытки и висят. "
                      "Что делать: mailadmin -> очередь, посмотреть адресатов и ошибки (greylisting, TLS, недоступен MX); "
                      "проверить исходящий порт 25 и PTR/SPF."),
    alert("mail-delivery-errors", "Высокая доля ошибок доставки",
          f'(sum(increase(stalwart_queue_rescheduled_total{{{J}}}[2h]) + increase(stalwart_delivery_dsn_perm_fail_total{{{J}}}[2h])) / '
          f'sum(increase(stalwart_delivery_attempt_start_total{{{J}}}[2h]))) > 0.6 and sum(increase(stalwart_delivery_attempt_start_total{{{J}}}[2h])) >= 8',
          for_="15m", severity="warning",
          summary="Более 60% попыток исходящей доставки за 2 часа закончились повтором или отказом",
          description="Большая часть попыток отправки неуспешна (при достаточном объёме — не менее 8 попыток). Чаще всего — репутация/"
                      "блокировка адреса сервера (DNSBL), сломанный DNS или TLS у получателей. Что делать: дашборд «Почта (Stalwart)», "
                      "ряд «Исходящая доставка», mailadmin -> очередь, проверить IP сервера в DNSBL."),
    alert("mail-auth-spike", "Всплеск неудачных входов",
          f'sum(increase(stalwart_auth_failed_total{{{J}}}[15m])) > 250', for_="10m", severity="warning",
          summary="Подбор паролей: более 250 неудачных входов за 15 минут",
          description="Неудачных аутентификаций заметно больше фона (обычный фон — десятки за 15 минут). Скорее всего, брутфорс "
                      "по почтовым аккаунтам. Stalwart банит адреса сам. Что делать: убедиться, что бан работает (дашборд «Почта: безопасность»), "
                      "при целевой атаке на конкретный ящик — сменить пароль и включить 2FA."),
    alert("mail-container-restarts", "Контейнеры почты перезапускаются",
          'increase(kube_pod_container_status_restarts_total{exported_namespace="mail"}[30m]) >= 2', for_="5m", severity="warning",
          summary="Контейнер {{ $labels.exported_container }} в поде {{ $labels.exported_pod }} (ns mail) перезапускался 2+ раза за 30 минут",
          description="Контейнер падает (OOM или ошибка). Что делать: `kubectl -n mail describe pod {{ $labels.exported_pod }}`, "
                      "`kubectl -n mail logs {{ $labels.exported_pod }} --previous`; проверить нагрузку на ноду m."),
]

HDR = ("Сгенерировано apps/mail/dashboards.py — НЕ ПРАВИТЬ РУКАМИ (правьте генератор и запустите: python3 -I apps/mail/dashboards.py).\n"
       "Применяет apps/monitoring/dashboards.sh. Папка Grafana: f-mail.")

write_yaml(os.path.join(HERE, "dashboards.yaml"),
           [d.manifest(NS, FOLDER), s.manifest(NS, FOLDER)],
           header=HDR + "\nДашборды: «Почта (Stalwart)» (mail-stalwart) и «Почта: безопасность и хранилище» (mail-security).")
write_yaml(os.path.join(HERE, "alerts.yaml"),
           [rule_group_manifest("mail-alerts", NS, FOLDER, rules)],
           header=HDR + "\nПравила алертов почты (Stalwart, порты 143/465/587). HTTPS-пробы и сроки TLS ведёт агент мониторинга.")
