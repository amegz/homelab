# Дашборды и алерты Grafana: как их делать

Правило проекта (`apps/monitoring/README.md`): **манифесты лежат рядом с приложением и в его namespace**. Дашборды и правила генерируются Python-скриптом из этой библиотеки, чтобы у всех был один стиль.

## Что где
| Файл | Назначение |
|---|---|
| `apps/monitoring/dashgen/dash.py` | библиотека: `Dash`, панели (`stat`, `gauge`, `timeseries`, `bargauge`, `table`, `state_timeline`, `piechart`), пороги (`steps`, `inv_steps`), `alert`, `rule_group_manifest`, `write_yaml` |
| `apps/monitoring/dashgen/check.py` | проверка: запросы исполняются на живой VictoriaMetrics, uid уникальны, панели не пересекаются, у панелей есть unit, у правил severity и summary |
| `apps/monitoring/folders.yaml` | папки Grafana с фиксированными uid (`f-cluster`, `f-network`, `f-storage`, `f-databases`, `f-virt`, `f-home`, `f-mail`, `f-git`, `f-observability`) |
| `apps/monitoring/dashboards.sh` | применяет все `*/dashboards.yaml` и `*/alerts.yaml` из репозитория |
| `<компонент>/dashboards.py` | генератор компонента (в git); пишет `dashboards.yaml` и `alerts.yaml` рядом |
| `<компонент>/dashboards.yaml`, `alerts.yaml` | результат (в git, применяется `dashboards.sh`) |

Запуск генератора: `python3 -I <компонент>/dashboards.py`. Источник данных один: VictoriaMetrics, uid `victoriametrics` (уже зашит в библиотеку).

## Как должен выглядеть дашборд
Структура сверху вниз:
1. **Ряд «Сводка»**: 4–6 плиток `stat` (w=4..6, h=4) — главное «жив/здоров/сколько» одним взглядом; пороги статусными цветами, состояния — `up_down_map()`/`ok_problem_map()`.
2. **Ряды по темам** («Ресурсы», «Трафик», «Ошибки»…): графики `timeseries` парами (w=12, h=8) или тройками (w=8); `bargauge` для топ-N и заполненности (w=12, h=6–8).
3. **Внизу** `table` с деталями (если нужна) — всегда последним.
- Не больше ~18 панелей на дашборд. Лучше два дашборда (обзор + подробности), чем один свалочный.
- Заголовки панелей короткие, по-русски. **У каждой панели `description`**: что показывает и что считается плохо.
- **Единицы обязательны** (`bytes`, `Bps`, `percent` для 0–100, `percentunit` для 0–1, `s`, `ms`, `ops`, `reqps`, `short`, `none`). У стат-плиток по возможности `decimals`.
- Цвета: серии — только `CAT` по порядку (библиотека сама красит запросы), статусы — только `GOOD/WARN/SERIOUS/CRIT` и только для состояния. Никаких двух осей, никаких радуг. Серий на графике ≤ 4–5 (больше — `legend="table"` или `bargauge`/`table`).
- Много серий из одного запроса (по подам, дискам): `colors=False` у `timeseries`, `legend="table"` и `calcs`, или топ-N через `topk(8, …)`.
- Переменные (`var_query`) для ноды/namespace/пода; в запросах **только `=~"$var"`** (иначе All не работает). Время по умолчанию `now-6h`, обновление `1m`.
- uid дашборда: `<компонент>-<имя>` латиницей, ≤ 40 символов, теги: латиница, строчные (`cluster`, `storage`…).
- В запросах использовать `$__rate_interval` для `rate()`/`increase()`.
- Нет метрики — не рисовать пустую панель. Сначала найти, что реально есть: `curl -s "$VM/api/v1/label/__name__/values?match[]={job=\"x\"}"`.

## Как делать алерты («разумные»)
Домашний кластер, один владелец, Telegram. Лучше мало и по делу, чем много и шумно.
- Только `critical` (надо действовать сейчас: риск потери данных, сервис лежит) и `warning` (разобраться в ближайшие дни). Без `info`.
- Каждое правило через `alert(uid, title, cond, for_, severity, summary, description)`. `cond` — PromQL, который возвращает серии **только когда плохо** (`up{job="x"} == 0`, `… < 0.1`). `for_` не меньше 5m для ресурсов, 2–3m для «сервис лежит».
- `summary` — одна строка с `{{ $labels.instance }}` и т.п.; `description` — что значит и **что делать** (куда смотреть, какая команда).
- `no_data="OK"` по умолчанию (нет серий = нормально). Для «компонент пропал» использовать `absent(up{job="x"})` в `cond`.
- Группы правил по компоненту: `rule_group_manifest(name, namespace, folder, rules)`; имя группы уникально; интервал 1m.
- Один владелец у каждого правила — не дублировать то, что делает другой компонент (см. задание).

## Проверка
```
kubectl -n monitoring port-forward svc/vmsingle-vm <ПОРТ>:8429 &
python3 -I apps/monitoring/dashgen/check.py --vm http://localhost:<ПОРТ> <компонент>/dashboards.yaml <компонент>/alerts.yaml
kubectl apply --dry-run=server -f <компонент>/dashboards.yaml -f <компонент>/alerts.yaml
```
`ПУСТО` у панели допустимо только если событие редкое и ты это объяснил; `ОШИБКА` и `НАРУШЕНИЕ` — чинить. Генератор и результат идут в git вместе. Применяет на прод `apps/monitoring/dashboards.sh` (не запускать без владельца).
