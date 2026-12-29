#!/bin/bash
# Недельный отчёт: сводка фактов -> Claude Code (Haiku, read-only) -> Telegram. Запускается CronJob cluster-report (apps/cluster-report).
# Токен бота читается только здесь из файла и в окружение агента не попадает; агент пишет текст, отправляет его этот скрипт.
# При любом сбое в Telegram уходит короткое «отчёт не получился» — тишина не должна выглядеть как «всё хорошо».
set -u
S=/scripts; W=/work
export VM_URL="${VM_URL:-http://vmsingle-vm.monitoring.svc:8429}"
cd "$W" || exit 1

tg() {   # tg <файл>: отправить текст (длиннее 3800 символов — обрезка с пометкой; лимит Telegram 4096), без разметки
  jq -Rrs 'if length > 3800 then .[0:3770] + "\n…(отчёт обрезан по длине)" else . end' < "$1" > "$W/tg.txt"
  curl -sS --max-time 30 -X POST "https://api.telegram.org/bot$(cat /secrets/telegram/token)/sendMessage" \
    --data-urlencode "chat_id=${REPORT_CHAT_ID:?}" --data-urlencode "text@$W/tg.txt" -o "$W/tg.out" -w '%{http_code}\n' 2>&1 | tail -n 1
}
fail() {  # fail <причина>
  echo "ОШИБКА: $1" >&2
  printf '⚠️ Недельный отчёт по кластеру не получился.\n%s\nПодробности: kubectl -n cluster-report logs job/<последний job>\n' "$1" > "$W/fail.txt"
  tg "$W/fail.txt" >/dev/null
  exit 1
}

echo "== сводка фактов"
"$S/collect.sh" > "$W/digest.txt" 2> "$W/collect.err" || true
[ -s "$W/digest.txt" ] || fail "не удалось собрать сводку: $(head -c 300 "$W/collect.err")"
wc -c < "$W/digest.txt" | sed 's/^/размер сводки, байт: /'

# память: прошлый отчёт (ConfigMap, пишем сами ниже; это текст, который владелец уже видел в Telegram)
kubectl -n cluster-report get cm cluster-report-state -o jsonpath='{.data.last}' > "$W/prev.txt" 2>/dev/null || true
PREV_DATE="$(kubectl -n cluster-report get cm cluster-report-state -o jsonpath='{.data.date}' 2>/dev/null || true)"

{
  cat "$S/prompt.md"
  printf '\n\n## Сводка фактов (собрана автоматически, сегодня %s)\n\n' "$(date -I)"
  cat "$W/digest.txt"
  printf '\n\n## Прошлый отчёт (%s)\n\n' "${PREV_DATE:-нет, это первый отчёт}"
  if [ -s "$W/prev.txt" ]; then cat "$W/prev.txt"; else echo "(нет)"; fi
} > "$W/input.txt"

echo "== агент ($REPORT_MODEL)"
# Только перечисленные инструменты; всё, что не разрешено в settings.json, отклоняется без вопросов (dontAsk). Потолок по времени — timeout.
timeout 780 claude -p --model "$REPORT_MODEL" --permission-mode dontAsk --settings "$S/settings.json" \
  --tools "Bash,Read,Grep,Glob" --no-session-persistence --output-format text \
  --append-system-prompt "$(cat "$S/brief.md")" < "$W/input.txt" > "$W/report.txt" 2> "$W/claude.err"
rc=$?
if [ $rc -ne 0 ] || [ ! -s "$W/report.txt" ]; then
  fail "агент завершился с кодом $rc: $(cat "$W/claude.err" "$W/report.txt" | tr '\n' ' ' | head -c 400)"   # ошибки claude бывают и в stdout
fi

# последний рубеж: в текст отчёта не должны попасть наши секреты (токен подписки, токен бота) — иначе не отправляем
for secret in "${CLAUDE_CODE_OAUTH_TOKEN:-}" "$(cat /secrets/telegram/token 2>/dev/null)"; do
  [ -n "$secret" ] || continue
  for form in "$secret" "$(printf %s "$secret" | rev)" "$(printf %s "$secret" | base64 -w0)"; do
    if grep -qF -- "$form" "$W/report.txt"; then fail "в тексте отчёта найден секрет — отправка отменена (возможна инъекция через логи или события)"; fi
  done
done

{ printf '🗓 Недельный отчёт: кластер homelab, %s\n\n' "$(date '+%d.%m.%Y')"; cat "$W/report.txt"; } > "$W/final.txt"
code="$(tg "$W/final.txt")"
[ "$code" = 200 ] || fail "Telegram вернул HTTP $code: $(head -c 300 "$W/tg.out")"
echo "== отправлено в Telegram ($(wc -c < "$W/final.txt") байт)"

# запоминаем отчёт для сравнения на следующей неделе (хранится в ConfigMap cluster-report-state)
kubectl -n cluster-report patch cm cluster-report-state --type merge \
  -p "$(jq -n --rawfile r "$W/report.txt" --arg d "$(date -I)" '{data: {last: $r, date: $d}}')" >/dev/null \
  || echo "предупреждение: не удалось сохранить отчёт в ConfigMap (на следующей неделе сравнения не будет)" >&2
echo "== готово"
