#!/bin/bash
# Недельная проверка версий ПО: check.py (что вышло нового) -> Claude Code (Haiku, БЕЗ инструментов, только объясняет changelog) -> Telegram.
# Запускается CronJob version-watch (apps/version-watch). Модель не ходит ни в сеть, ни в кластер: все данные приходят ей текстом через stdin.
# Если новых релизов нет — модель не вызывается вовсе, в Telegram уходит короткая строка. При любом сбое — «проверка не получилась».
set -u
S=/scripts; W=/work
cd "$W" || exit 1

tg() {   # tg <файл>: отправить текст (длиннее 3800 символов — обрезка с пометкой; лимит Telegram 4096), без разметки
  jq -Rrs 'if length > 3800 then .[0:3770] + "\n…(сообщение обрезано по длине)" else . end' < "$1" > "$W/tg.txt"
  curl -sS --max-time 30 -X POST "https://api.telegram.org/bot$(cat /secrets/telegram/token)/sendMessage" \
    --data-urlencode "chat_id=${REPORT_CHAT_ID:?}" --data-urlencode "text@$W/tg.txt" -o "$W/tg.out" -w '%{http_code}\n' 2>&1 | tail -n 1
}
fail() {  # fail <причина>
  echo "ОШИБКА: $1" >&2
  printf '⚠️ Проверка версий ПО не получилась.\n%s\nПодробности: kubectl -n version-watch logs job/<последний job>\n' "$1" > "$W/fail.txt"
  tg "$W/fail.txt" >/dev/null
  exit 1
}

send_all() {   # send_all <файл>: отправить текст одним или несколькими сообщениями (части по абзацам, номера «1/3»); код 200 при успехе
  local n i code=200 f
  rm -rf "$W/parts"; n="$(python3 -I "$S/split_msg.py" "$1" "$W/parts")"
  i=0
  for f in "$W"/parts/part-*.txt; do
    i=$((i+1))
    [ "$n" -gt 1 ] && sed -i "1s|^|(${i}/${n}) |" "$f"
    c="$(tg "$f")"; [ "$c" = 200 ] || { code="$c"; break; }
    [ "$i" -lt "$n" ] && sleep 1
  done
  echo "$code"
}

echo "== состояние (что уже сообщали)"
kubectl -n version-watch get cm version-watch-state -o jsonpath='{.data.state}' > "$W/state.json" 2>/dev/null || echo '{"reported":{}}' > "$W/state.json"

echo "== проверка версий (GitHub, Artifact Hub, Docker Hub, Plex)"
python3 -I "$S/check.py" --env /config/cluster.env --watchlist "$S/watchlist.json" --state "$W/state.json" --out-dir "$W/out" 2> "$W/check.err" \
  || fail "check.py упал: $(tail -n 3 "$W/check.err" | tr '\n' ' ' | head -c 300)"
cat "$W/check.err"
R="$W/out/result.json"
NEW="$(jq '.new | length' "$R")"; ERR="$(jq '.errors | length' "$R")"; CHK="$(jq '.checked' "$R")"

# хвост сообщения: что ждёт обновления (сообщали раньше) и что не удалось проверить — собирается скриптом, не моделью
{
  jq -r 'if (.pending | length) > 0 then "\nЖдут обновления (сообщали раньше):\n" + (.pending | map("— " + .) | join("\n")) else empty end' "$R"
  jq -r 'if (.errors | length) > 0 then "\nНе удалось проверить:\n" + (.errors | map("— " + .) | join("\n")) else empty end' "$R"
} > "$W/footer.txt"
[ "$ERR" -lt "$CHK" ] || fail "ни один источник не ответил (проверено 0 из $CHK): $(head -c 300 "$W/footer.txt" | tr '\n' ' ')"

if [ "$NEW" -eq 0 ]; then
  { printf '📦 Проверка версий ПО (%s): новых релизов нет. Проверено компонентов: %s.\n' "$(date '+%d.%m.%Y')" "$CHK"; cat "$W/footer.txt"; } > "$W/final.txt"
  code="$(send_all "$W/final.txt")"
  [ "$code" = 200 ] || fail "Telegram вернул HTTP $code: $(head -c 300 "$W/tg.out")"
  echo "== новых нет, коротко отправлено в Telegram"; exit 0
fi

echo "== модель ($REPORT_MODEL): разбор changelog $NEW компонентов, вход $(wc -c < "$W/out/digest.txt") байт"
{ cat "$S/prompt.md"; printf '\n\n## Данные проверки\n\n'; cat "$W/out/digest.txt"; } > "$W/input.txt"
# --tools "" — у модели нет ни одного инструмента: только текст на входе и текст на выходе
timeout 600 claude -p --model "$REPORT_MODEL" --tools "" --no-session-persistence --output-format text \
  --append-system-prompt "$(cat "$S/brief.md")" < "$W/input.txt" > "$W/report.txt" 2> "$W/claude.err"
rc=$?
if [ $rc -ne 0 ] || [ ! -s "$W/report.txt" ]; then
  fail "модель завершилась с кодом $rc: $(cat "$W/claude.err" "$W/report.txt" | tr '\n' ' ' | head -c 400)"
fi

# последний рубеж: секреты в тексте — не отправляем (токен подписки, токен бота; открытый вид, base64, задом наперёд)
for secret in "${CLAUDE_CODE_OAUTH_TOKEN:-}" "$(cat /secrets/telegram/token 2>/dev/null)"; do
  [ -n "$secret" ] || continue
  for form in "$secret" "$(printf %s "$secret" | rev)" "$(printf %s "$secret" | base64 -w0)"; do
    if grep -qF -- "$form" "$W/report.txt"; then fail "в тексте найден секрет — отправка отменена"; fi
  done
done

{ printf '📦 Новые версии ПО в кластере, %s\n\n' "$(date '+%d.%m.%Y')"; cat "$W/report.txt"; cat "$W/footer.txt"; } > "$W/final.txt"
code="$(send_all "$W/final.txt")"
[ "$code" = 200 ] || fail "Telegram вернул HTTP $code: $(head -c 300 "$W/tg.out")"
echo "== отправлено в Telegram ($(wc -c < "$W/final.txt") байт)"

# запоминаем, о чём сообщили (не повторяем из недели в неделю; в «ждут обновления» они попадут сами)
jq --slurpfile r "$R" '.reported = ((.reported // {}) + ($r[0].new | map({key: .id, value: .latest}) | from_entries))' "$W/state.json" > "$W/state.new.json" \
  && kubectl -n version-watch patch cm version-watch-state --type merge -p "$(jq -n --rawfile s "$W/state.new.json" '{data: {state: $s}}')" >/dev/null \
  || echo "предупреждение: не удалось сохранить состояние (на следующей неделе о тех же релизах напомним ещё раз)" >&2
echo "== готово"
