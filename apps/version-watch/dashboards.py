"""Генератор алертов Grafana для недельной проверки версий ПО (apps/version-watch): сторожок «проверка не приходит».

Запуск: python3 -I apps/version-watch/dashboards.py  -> alerts.yaml рядом со скриптом. Дашборда нет: показывать нечего.
Упавший Job ловит общий алерт «Job упал» (kube/dashboards); здесь только то, чего он не видит: CronJob не запускается вовсе
(образ не тянется, нода nas недоступна, CronJob приостановлен) или ни разу не завершился успешно.
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../monitoring/dashgen"))
from dash import *  # noqa: E402,F401,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "version-watch", "f-cluster"
KS = 'exported_namespace="version-watch",cronjob="version-watch"'    # метки kube-state-metrics

HEADER = """Алерты недельной проверки версий ПО (папка Grafana f-cluster). СГЕНЕРИРОВАНО apps/version-watch/dashboards.py — руками не править.
Применяет apps/monitoring/dashboards.sh."""

# успешный запуск был, но давно (интервал 7 суток + двое суток запаса) — ИЛИ CronJob старше 10 суток и успехов нет вовсе
STALE = (f'(time() - max(kube_cronjob_status_last_successful_time{{{KS}}}) > 777600) '
         f'or ((time() - max(kube_cronjob_created{{{KS}}}) > 864000) unless on() max(kube_cronjob_status_last_successful_time{{{KS}}}))')

rules = [
    alert("version-watch-stale", "Проверка версий ПО не приходит",
          STALE, for_="30m", severity="warning",
          summary="Проверка версий ПО: нет успешного запуска больше 9 суток",
          description="CronJob version-watch (среда 10:00 UTC) не завершался успешно. Проверить: "
                      "kubectl -n version-watch get cronjob,job,pod; kubectl -n version-watch describe pod <под> "
                      "(не тянется образ с registry.example.com — не истёк ли токен в Secret registry-pull? токен подписки в Secret claude-oauth? нода nas недоступна? CronJob приостановлен?); "
                      "логи: kubectl -n version-watch logs job/<имя>. Пробный запуск: kubectl -n version-watch create job watch-test --from=cronjob/version-watch."),
]
write_yaml(os.path.join(HERE, "alerts.yaml"), [rule_group_manifest("version-watch-alerts", NS, FOLDER, rules)], header=HEADER)
