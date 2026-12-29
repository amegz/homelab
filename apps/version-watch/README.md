# Проверка версий ПО

CronJob на `nas` (среда 10:00 UTC): `scripts/check.py` сравнивает версии из `cluster.env` с источниками из `watchlist.json`, модель (без инструментов) кратко разбирает changelog, итог — в Telegram.

**Устройство**
- Образ — тот же, что у [cluster-report](../cluster-report/); секреты копируются из `monitoring` и `cluster-report`.
- Доступа к объектам приложений нет; состояние «что уже сообщали» — ConfigMap `version-watch-state`.
- Выход в сеть ограничен CiliumNetworkPolicy.

**Особенности**
- `cluster.env` копируется в ConfigMap: после смены версии повторить `install.sh`.
- Необязательный Secret `github-token` (ключ `token`) поднимает лимит GitHub API.
- Сбросить состояние: `kubectl -n version-watch patch cm version-watch-state --type merge -p '{"data":{"state":"{\"reported\":{}}"}}'`.
