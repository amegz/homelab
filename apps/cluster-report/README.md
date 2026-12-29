# Отчёт о кластере

CronJob на `nas` (понедельник 09:00 UTC): скрипт собирает сводку, Claude Code разбирает её и проверяет детали, результат уходит в Telegram.

**Безопасность**
- RBAC только на чтение, без Secret и ConfigMap (кроме записи своей памяти `cluster-report-state`).
- Набор команд агента ограничен `scripts/settings.json`.
- CiliumNetworkPolicy: apiserver, VictoriaMetrics, DNS, Anthropic, Telegram.
- Перед отправкой текст проверяется на наличие токенов.

**Установка**
1. `build.sh` (с `PUSH=1` — отправить образ в реестр).
2. `install.sh` (копирует `telegram-bot` из `monitoring`).
3. **Токен реестра:** deploy token с `read_registry`, затем `kubectl -n cluster-report create secret docker-registry registry-pull --docker-server=registry.example.com --docker-username=<имя> --docker-password=<токен>`.
4. Токен модели: `claude setup-token`, затем Secret `claude-oauth` (ключ `token`).

Пробный запуск: `kubectl -n cluster-report create job report-test --from=cronjob/cluster-report`.
