"""Генератор дашборда и алертов Grafana для SFTPGo (файловый менеджер и SFTP на nas) и haproxy sftp-edge на n3.

Запуск: python3 -I apps/files/dashboards.py  -> dashboards.yaml, alerts.yaml рядом со скриптом.
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../monitoring/dashgen"))
from dash import *  # noqa: E402,F401,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "files", "f-home"
J = 'job="files/sftpgo"'

HEADER = """Дашборд и алерты SFTPGo (папка Grafana f-home). СГЕНЕРИРОВАНО apps/files/dashboards.py — руками не править.
Применяет apps/monitoring/dashboards.sh. Метрики: SFTPGo (job files/sftpgo), cAdvisor для haproxy sftp-edge на n3, kube-state-metrics."""

d = Dash("SFTPGo — файлы", "files-sftpgo", tags=["home", "files", "sftp"],
         description="SFTPGo на nas: файловый менеджер (web) и SFTP; входы, передачи, ресурсы и IPv4-вход через haproxy на n3.")

# ------------------------------------------------------------------ Сводка
d.row("Сводка")
d.add(stat("SFTPGo", f"up{{{J}}}", unit="none", thresholds=steps((1, GOOD), base=CRIT), mappings=up_down_map(),
           color_mode="background", graph=False,
           description="Отдаёт ли SFTPGo метрики. DOWN — под лежит: SFTP и web files.example.com недоступны."), w=4, h=4)
d.add(stat("База данных", f"sftpgo_dataprovider_availability{{{J}}}", unit="none",
           thresholds=steps((1, GOOD), base=CRIT), mappings=up_down_map(), color_mode="background", graph=False,
           description="Доступность хранилища пользователей и сессий SFTPGo (SQLite в /var/lib/sftpgo-state). DOWN — входы невозможны."),
      w=4, h=4)
d.add(stat("Соединения сейчас", f"sftpgo_active_connections{{{J}}}", unit="none", decimals=0,
           description="Активные соединения SFTP и web-клиента прямо сейчас."), w=4, h=4)
d.add(stat("Успешных входов за 24 ч", f"sum(increase(sftpgo_login_ok_total{{{J}}}[1d]))", unit="none", decimals=0,
           graph=False, description="Успешные аутентификации за сутки (SFTP по ключу и вход через OIDC GitLab)."), w=4, h=4)
d.add(stat("Неудачных входов за 24 ч", f"sum(increase(sftpgo_login_ko_total{{{J}}}[1d]))", unit="none", decimals=0,
           thresholds=steps((10, WARN), (50, CRIT)), graph=False,
           description="Отказы аутентификации за сутки. Единицы-десятки — фоновый перебор паролей из интернета (порт 2222 открыт), "
                       "сотни — серьёзная атака или сломанный клиент. Вход только по ключам, поэтому подбор пароля безуспешен."), w=4, h=4)
d.add(stat("Передано за 24 ч", f"sum(increase(sftpgo_upload_size{{{J}}}[1d])) + sum(increase(sftpgo_download_size{{{J}}}[1d]))",
           unit="bytes", decimals=1, graph=False,
           description="Объём файлов, переданных через SFTPGo за сутки (загрузки и скачивания вместе)."), w=4, h=4)

# ------------------------------------------------------------------ Подключения и входы
d.row("Подключения и входы")
d.add(timeseries("Активные соединения", [(f"sftpgo_active_connections{{{J}}}", "соединения")], unit="none", decimals=0, minv=0,
                 description="Число одновременных соединений. Постоянно растущая линия — зависшие сессии."), w=8, h=8)
d.add(timeseries("Входы: успех и отказ",
                 [(f"sum(increase(sftpgo_login_ok_total{{{J}}}[$__rate_interval]))", "успешные"),
                  (f"sum(increase(sftpgo_login_ko_total{{{J}}}[$__rate_interval]))", "отказы")],
                 unit="none", decimals=0, minv=0,
                 description="Попытки входа за интервал. Одиночные отказы группами по 3 — боты, перебирающие пароли; "
                             "алерт files-login-failures срабатывает на серию от 10 отказов за 15 минут."), w=8, h=8)
d.add(timeseries("Попытки по способам входа",
                 [(f"sum(increase(sftpgo_public_key_login_attempts_total{{{J}}}[$__rate_interval]))", "ключ SSH"),
                  (f"sum(increase(sftpgo_idp_login_attempts_total{{{J}}}[$__rate_interval]))", "OIDC (GitLab)"),
                  (f"sum(increase(sftpgo_password_login_attempts_total{{{J}}}[$__rate_interval]))", "пароль"),
                  (f"sum(increase(sftpgo_keyboard_interactive_login_attempts_total{{{J}}}[$__rate_interval]))", "keyboard-interactive")],
                 unit="none", decimals=0, minv=0,
                 description="Чем пытаются войти. Легитимный вход — ключ (SFTP) и OIDC (web). Пароль у нас отключён, поэтому "
                             "его попытки — это сканеры."), w=8, h=8)

# ------------------------------------------------------------------ Передача данных
d.row("Передача данных")
d.add(timeseries("Скорость передачи",
                 [(f"sum(rate(sftpgo_upload_size{{{J}}}[$__rate_interval]))", "загрузка на nas"),
                  (f"sum(rate(sftpgo_download_size{{{J}}}[$__rate_interval]))", "скачивание с nas")],
                 unit="Bps", decimals=1, minv=0,
                 description="Скорость файловых передач через SFTPGo (без служебного трафика). Загрузка на tank и скачивание с него."),
      w=8, h=8)
d.add(timeseries("Передачи и ошибки",
                 [(f"sum(increase(sftpgo_uploads_total{{{J}}}[$__rate_interval]))", "загрузок"),
                  (f"sum(increase(sftpgo_downloads_total{{{J}}}[$__rate_interval]))", "скачиваний"),
                  (f"sum(increase(sftpgo_upload_errors_total{{{J}}}[$__rate_interval])) + sum(increase(sftpgo_download_errors_total{{{J}}}[$__rate_interval]))", "ошибок")],
                 unit="none", decimals=0, minv=0,
                 description="Число завершённых передач за интервал и ошибки передач (обрыв, нет места, нет прав). Ошибки должны быть нулевыми."),
      w=8, h=8)
d.add(timeseries("HTTP-запросы (web и API)",
                 [(f"sum(rate(sftpgo_http_req_total{{{J}}}[$__rate_interval]))", "все"),
                  (f"sum(rate(sftpgo_http_client_errors_total{{{J}}}[$__rate_interval]))", "4xx"),
                  (f"sum(rate(sftpgo_http_server_errors_total{{{J}}}[$__rate_interval]))", "5xx")],
                 unit="reqps", decimals=2, minv=0,
                 description="Запросы к web-интерфейсу и API SFTPGo (включая пробы). Рост 5xx — внутренняя ошибка SFTPGo, смотреть логи пода; "
                             "4xx — обращения без авторизации и к несуществующим путям, фоново нормально."), w=8, h=8)

# ------------------------------------------------------------------ SSH
d.row("SSH")
d.add(timeseries("Начальные SSH-подключения",
                 [(f"sum(increase(sftpgo_no_auth_total{{{J}}}[$__rate_interval]))", "none-аутентификация")],
                 unit="none", decimals=0, minv=0,
                 description="Каждое новое SSH-подключение начинается с пробного «none»-запроса, поэтому метрика отражает число подключений (включая сканеры и пробы доступности порта 2222)."),
      w=12, h=7)
d.add(timeseries("SSH-команды (scp, rsync)",
                 [(f"sum(increase(sftpgo_ssh_commands_total{{{J}}}[$__rate_interval]))", "команд"),
                  (f"sum(increase(sftpgo_ssh_command_errors_total{{{J}}}[$__rate_interval]))", "ошибок")],
                 unit="none", decimals=0, minv=0,
                 description="Команды поверх SSH (scp/rsync/git) и их ошибки. Для обычного sftp-клиента остаются нулевыми."), w=12, h=7)

# ------------------------------------------------------------------ Ресурсы
d.row("Ресурсы")
d.add(timeseries("CPU SFTPGo", [(f"rate(process_cpu_seconds_total{{{J}}}[$__rate_interval])", "CPU (ядер)")],
                 unit="short", decimals=3, minv=0,
                 description="Использование процессором процесса SFTPGo в ядрах (1 = одно ядро). Запрос пода — 0,1 ядра. "
                             "cAdvisor для подов nas не собирается, поэтому показана метрика самого процесса."), w=8, h=7)
d.add(timeseries("Память SFTPGo",
                 [(f"process_resident_memory_bytes{{{J}}}", "RSS процесса"),
                  ('max(kube_pod_container_resource_limits{exported_namespace="files",exported_container="sftpgo",resource="memory"})', "лимит контейнера")],
                 unit="bytes", decimals=1, minv=0,
                 description="Резидентная память против лимита контейнера (2 ГиБ). Приближение к лимиту — риск OOM при больших передачах."),
      w=8, h=7)
d.add(timeseries("sftp-edge (haproxy на n3): трафик",
                 [(f"sum(rate(container_network_receive_bytes_total{{namespace=\"files\",pod=~\"sftp-edge-.*\"}}[$__rate_interval]))", "приём"),
                  (f"sum(rate(container_network_transmit_bytes_total{{namespace=\"files\",pod=~\"sftp-edge-.*\"}}[$__rate_interval]))", "отдача")],
                 unit="Bps", decimals=1, minv=0,
                 description="IPv4-вход SFTP: haproxy на n3 пересылает соединения на nas с PROXY protocol. Если трафика нет, а клиенты по IPv4 жалуются — "
                             "смотреть под sftp-edge (kubectl -n files get pods)."), w=8, h=7)

# ------------------------------------------------------------------ Таблица


def by_method(metric):
    items = [("пароль", "password"), ("ключ SSH", "public_key"), ("OIDC (GitLab)", "idp"), ("keyboard-interactive", "keyboard_interactive"),
             ("ключ + пароль", "key_and_password"), ("TLS-сертификат", "tls_cert")]
    parts = [f'label_replace(sftpgo_{k}_login_{metric}_total{{{J}}}, "method", "{n}", "", "")' for n, k in items]
    return "max by(method)(" + " or ".join(parts) + ")"


t = table("Входы по способам (с запуска пода)",
          [(by_method("attempts"), ""), (by_method("ok"), ""), (by_method("ko"), "")],
          description="Накопленные с момента запуска пода попытки, успехи и отказы по способам входа. Ожидаемо: успехи — у ключа SSH и OIDC; "
                      "отказы — у пароля (пароль отключён, это сканеры).", unit="short")
t["transformations"] = [
    {"id": "joinByField", "options": {"byField": "method", "mode": "outer"}},
    {"id": "organize", "options": {"excludeByName": {"Time": True, "Time 1": True, "Time 2": True, "Time 3": True},
                                   "indexByName": {"method": 0, "Value #A": 1, "Value #B": 2, "Value #C": 3},
                                   "renameByName": {"method": "Способ", "Value #A": "Попыток", "Value #B": "Успешно", "Value #C": "Отказов"}}}]
t["fieldConfig"]["overrides"] = [
    {"matcher": {"id": "byName", "options": n}, "properties": [{"id": "unit", "value": "short"}, {"id": "decimals", "value": 0}]}
    for n in ("Попыток", "Успешно", "Отказов")]
d.row("Детали")
d.add(t, w=24, h=8)

out = [d.manifest(NS, FOLDER)]
write_yaml(os.path.join(HERE, "dashboards.yaml"), out, header=HEADER)

# ------------------------------------------------------------------ Алерты
rules = [
    alert("files-sftpgo-down", "SFTPGo: нет метрик",
          f'absent(up{{{J}}}) or up{{{J}}} == 0', for_="10m", severity="warning",
          summary="SFTPGo: сервис не отдаёт метрики больше 10 минут",
          description="Файловый менеджер и SFTP на nas, вероятно, недоступны. Проверить: kubectl -n files get pods; "
                      "kubectl -n files logs deploy/sftpgo -c sftpgo. Частая причина — перезагрузка nas."),
    alert("files-dataprovider-down", "SFTPGo: база данных недоступна",
          f"sftpgo_dataprovider_availability{{{J}}} == 0", for_="5m", severity="warning",
          summary="SFTPGo: хранилище пользователей недоступно больше 5 минут",
          description="SFTPGo не может читать базу (SQLite в /var/lib/sftpgo-state на NVMe nas): входы невозможны. "
                      "Проверить логи пода и свободное место/права каталога на nas."),
    alert("files-login-failures", "SFTPGo: всплеск неудачных входов",
          f"sum(increase(sftpgo_login_ko_total{{{J}}}[15m])) > 9", for_="5m", severity="warning",
          summary="SFTPGo: серия неудачных входов (10 и более за 15 минут)",
          description="Похоже на подбор паролей к SFTP (фон бывает группами по 3 отказа — это не повод для тревоги). Вход разрешён только по ключам "
                      "участников группы homelab, подбор безуспешен. Посмотреть источники в логах: kubectl -n files logs deploy/sftpgo -c sftpgo | grep -i login. "
                      "Если атака долгая — закрыть порт 2222 на haproxy n3 или ограничить адреса."),
]
write_yaml(os.path.join(HERE, "alerts.yaml"), [rule_group_manifest("files-alerts", NS, FOLDER, rules)], header=HEADER)
