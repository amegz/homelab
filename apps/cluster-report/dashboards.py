"""Генератор алертов Grafana для недельного отчёта о кластере (apps/cluster-report): сторожок «отчёт не приходит».

Запуск: python3 -I apps/cluster-report/dashboards.py  -> alerts.yaml рядом со скриптом. Дашборда нет: в нём нечего показывать.
Упавший Job ловит общий алерт «Job упал» (kube/dashboards), здесь только то, чего он не видит: CronJob не запускается вовсе
(образ не тянется, нода nas недоступна, CronJob приостановлен) или ни разу не завершился успешно.
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../monitoring/dashgen"))
from dash import *  # noqa: E402,F401,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "cluster-report", "f-cluster"
KS = 'exported_namespace="cluster-report",cronjob="cluster-report"'    # метки kube-state-metrics

HEADER = """Алерты недельного отчёта о кластере (папка Grafana f-cluster). СГЕНЕРИРОВАНО apps/cluster-report/dashboards.py — руками не править.
Применяет apps/monitoring/dashboards.sh."""

# успешный запуск был, но давно (интервал 7 суток + сутки запаса) — ИЛИ CronJob старше 9 суток и успехов нет вовсе
STALE = (f'(time() - max(kube_cronjob_status_last_successful_time{{{KS}}}) > 691200) '
         f'or ((time() - max(kube_cronjob_created{{{KS}}}) > 777600) unless on() max(kube_cronjob_status_last_successful_time{{{KS}}}))')

rules = [
    alert("cluster-report-stale", "Недельный отчёт о кластере не приходит",
          STALE, for_="30m", severity="warning",
          summary="Недельный отчёт о кластере: нет успешного запуска больше 8 суток",
          description="CronJob cluster-report (понедельник 09:00 UTC) не завершался успешно. Проверить: "
                      "kubectl -n cluster-report get cronjob,job,pod; kubectl -n cluster-report describe pod <под> "
                      "(не тянется образ с registry.example.com? нет Secret claude-oauth — токен `claude setup-token` мог истечь? нода nas недоступна? CronJob приостановлен?); "
                      "логи: kubectl -n cluster-report logs job/<имя>. Пробный запуск: kubectl -n cluster-report create job report-test --from=cronjob/cluster-report."),
]
write_yaml(os.path.join(HERE, "alerts.yaml"), [rule_group_manifest("cluster-report-alerts", NS, FOLDER, rules)], header=HEADER)
