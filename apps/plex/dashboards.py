"""Генератор дашборда и алертов Grafana для Plex (метрики plex-exporter + ресурсы ноды nas).

Запуск: python3 -I apps/plex/dashboards.py  -> dashboards.yaml, alerts.yaml рядом со скриптом.
"""
import os
import sys

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "../monitoring/dashgen"))
from dash import *  # noqa: E402,F401,F403

HERE = os.path.dirname(os.path.abspath(__file__))
NS, FOLDER = "plex", "f-home"
EXP = 'job="plex/plex-exporter"'
NAS = 'on(instance) group_left() node_uname_info{nodename="nas"}'      # привязка метрик node-exporter к ноде nas

HEADER = """Дашборд и алерты Plex (папка Grafana f-home). СГЕНЕРИРОВАНО apps/plex/dashboards.py — руками не править.
Применяет apps/monitoring/dashboards.sh. Метрики: plex-exporter (сессии, транскодирование, размеры библиотек) и node-exporter ноды nas."""

d = Dash("Plex", "plex-overview", tags=["home", "plex"],
         description="Plex Media Server на nas: сессии, транскодирование, библиотеки, нагрузка ноды.")

# ------------------------------------------------------------------ Сводка
d.row("Сводка")
d.add(stat("Plex", f"plex_up{{{EXP}}}", unit="none", thresholds=steps((1, GOOD), base=CRIT), mappings=up_down_map(),
           color_mode="background", graph=False,
           description="Отвечает ли сам сервер Plex экспортёру (plex_up). DOWN — Plex недоступен или экспортёр потерял связь."),
      w=4, h=4)
d.add(stat("Играют сейчас", f'sum(plex_sessions_count{{{EXP},state="playing"}})', unit="none", decimals=0,
           description="Сессии воспроизведения в состоянии «играет» (все пользователи)."), w=4, h=4)
d.add(stat("На паузе", f'sum(plex_sessions_count{{{EXP},state="paused"}})', unit="none", decimals=0,
           description="Сессии на паузе: клиент подключён, но не играет."), w=4, h=4)
d.add(stat("Видео-транскодов", f"sum(plex_video_transcode_sessions_count{{{EXP}}})", unit="none", decimals=0,
           thresholds=steps((2, WARN), (4, CRIT)),
           description="Сколько видео сейчас перекодируется на лету. Каждый транскод заметно грузит CPU nas; "
                       "2 и больше — жёлтый, 4 — красный. Прямое воспроизведение (direct play) транскодом не считается."),
      w=4, h=4)
d.add(stat("Аудио-транскодов", f"sum(plex_audio_transcode_sessions_count{{{EXP}}})", unit="none", decimals=0,
           description="Сколько аудиопотоков перекодируется (лёгкая нагрузка)."), w=4, h=4)
p = stat("Версия сервера", f"plex_info{{{EXP}}}", unit="none", graph=False, color_mode="none",
         description="Версия Plex Media Server (из plex_info). Обновляется сменой образа в cluster.env.")
p["targets"][0]["legendFormat"] = "{{version}}"
p["options"]["textMode"] = "name"
p["options"]["text"] = {"valueSize": 22}
d.add(p, w=4, h=4)

# ------------------------------------------------------------------ Активность
d.row("Активность")
d.add(timeseries("Сессии", [(f'sum(plex_sessions_count{{{EXP},state="playing"}})', "играют"),
                            (f'sum(plex_sessions_count{{{EXP},state="paused"}})', "на паузе")],
                 unit="none", decimals=0, minv=0, stack=True,
                 description="Число сессий по состояниям. Сам по себе рост не проблема; смотреть вместе с транскодированием и загрузкой CPU."),
      w=12, h=8)
d.add(timeseries("Транскодирование", [(f"sum(plex_video_transcode_sessions_count{{{EXP}}})", "видео"),
                                       (f"sum(plex_audio_transcode_sessions_count{{{EXP}}})", "аудио")],
                 unit="none", decimals=0, minv=0,
                 description="Перекодируемые потоки. Видео-транскод — главный потребитель CPU Plex; HEVC на проекторе M10 всегда уходит в H.264."),
      w=12, h=8)

# ------------------------------------------------------------------ Ресурсы (нода nas)
d.row("Ресурсы (нода nas)")
d.add(timeseries("CPU ноды nas",
                 [(f'100 * (1 - avg(rate(node_cpu_seconds_total{{mode="idle"}}[$__rate_interval]) * {NAS}))', "занято"),
                  (f'100 * avg(rate(node_cpu_seconds_total{{mode="iowait"}}[$__rate_interval]) * {NAS})', "ожидание диска")],
                 unit="percent", decimals=1, minv=0, maxv=100,
                 description="Загрузка CPU всей ноды nas (Plex, Syncthing, ВМки и др.). Постоянно выше 85% — транскодирование душит остальное. "
                             "Метрик cAdvisor для подов nas в кластере нет, поэтому показана нода."),
      w=8, h=8)
d.add(timeseries("Память ноды nas",
                 [(f"100 * (1 - node_memory_MemAvailable_bytes * {NAS} / (node_memory_MemTotal_bytes * {NAS}))", "занято")],
                 unit="percent", decimals=1, minv=0, maxv=100,
                 description="Доля занятой памяти ноды nas (без кэша ФС: считается от MemAvailable). Выше 90% — риск OOM-убийства Plex (лимит пода 8 ГиБ)."),
      w=8, h=8)
d.add(timeseries("Сетевой трафик nas (br0)",
                 [(f'rate(node_network_receive_bytes_total{{device="br0"}}[$__rate_interval]) * {NAS}', "приём"),
                  (f'rate(node_network_transmit_bytes_total{{device="br0"}}[$__rate_interval]) * {NAS}', "отдача")],
                 unit="Bps", decimals=1, minv=0,
                 description="Трафик моста br0 — единственного порта nas, то есть все стримы Plex плюс Syncthing, SFTP и прочее. "
                             "Пики отдачи при активных сессиях — потоки к клиентам. В самом экспортёре Plex метрик пропускной способности нет."),
      w=8, h=8)

# ------------------------------------------------------------------ Библиотеки
d.row("Библиотеки")
d.add(bargauge("Элементов в библиотеках", f"sort_desc(plex_media_count{{{EXP}}})", unit="short", decimals=0,
               legend="{{title}}",
               description="Размер каждой библиотеки Plex (серии и эпизоды посчитаны отдельно). Данные обновляются раз в 15 минут (тяжёлый сбор)."),
      w=12, h=9)
t = table("Библиотеки", [(f"max by(title, type)(plex_media_count{{{EXP}}})", "")],
          description="Библиотеки Plex: название, тип и число элементов. Тип show_episode — эпизоды сериалов, artist — исполнители.",
          rename={"title": "Библиотека", "type": "Тип", "Value": "Элементов"}, sort_by="Элементов", unit="short")
t["fieldConfig"]["overrides"] = [{"matcher": {"id": "byName", "options": "Элементов"},
                                  "properties": [{"id": "unit", "value": "short"}, {"id": "decimals", "value": 0}]}]
d.add(t, w=12, h=9)

# ------------------------------------------------------------------ Экспортёр
d.row("Экспортёр")
d.add(state_timeline("Доступность", [(f'up{{{EXP}}}', "экспортёр отдаёт метрики"),
                                     (f"plex_up{{{EXP}}}", "связь экспортёра с Plex")],
                     description="Зелёное — всё работает. Красное «экспортёр» — vmagent не может достучаться до exporter; "
                                 "красное «связь с Plex» — экспортёр жив, но не получает ответ от сервера Plex."),
      w=12, h=6)
d.add(timeseries("Время сбора метрик", [(f"scrape_duration_seconds{{{EXP}}}", "сбор")], unit="s", decimals=2, minv=0,
                 description="Сколько vmagent ждёт ответа экспортёра. Секунды и больше (таймаут 30 с) — Plex отвечает медленно."),
      w=12, h=6)

out = [d.manifest(NS, FOLDER)]
write_yaml(os.path.join(HERE, "dashboards.yaml"), out, header=HEADER)

# ------------------------------------------------------------------ Алерты
rules = [
    alert("plex-exporter-down", "Plex: экспортёр не отдаёт метрики",
          f'absent(up{{{EXP}}}) or up{{{EXP}}} == 0', for_="10m", severity="warning",
          summary="Plex: plex-exporter не отдаёт метрики больше 10 минут",
          description="Мониторинг Plex слеп (сессии, транскоды, библиотеки). Проверить: kubectl -n plex get pods,"
                      " kubectl -n plex logs deploy/plex-exporter. Частая причина — перезагрузка nas или рестарт пода (тогда пройдёт само)."),
    alert("plex-server-unreachable", "Plex: экспортёр не видит сервер",
          f"plex_up{{{EXP}}} == 0", for_="10m", severity="warning",
          summary="Plex: экспортёр не получает ответ от сервера Plex больше 10 минут",
          description="Экспортёр жив, но plex_up=0: Plex не отвечает на plex:32400 или токен PlexOnlineToken стал недействителен."
                      " Проверить: kubectl -n plex get pods; kubectl -n plex logs deploy/plex-exporter; логи пода plex."
                      " Если Plex в порядке — переснять токен (apps/plex/save-identity.sh)."),
]
write_yaml(os.path.join(HERE, "alerts.yaml"), [rule_group_manifest("plex-alerts", NS, FOLDER, rules)], header=HEADER)
