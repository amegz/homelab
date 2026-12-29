#!/bin/bash
# Сохраняет идентичность работающего Plex (MachineIdentifier + токен аккаунта) в Secret plex-identity (ns plex).
# Зачем: чистый редеплой (пустой /config) поднимает ТОТ ЖЕ сервер в аккаунте без нового claim-токена; initContainer prefs кладёт эти ключи, если их нет в Preferences.xml.
# Запускать один раз и после повторного claim. Значения нигде не печатаются; на диске лишь во временном каталоге 0700, он удаляется.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
KEYS=(MachineIdentifier PlexOnlineToken PlexOnlineUsername PlexOnlineMail PlexOnlineHome)
D="$(mktemp -d)"; chmod 700 "$D"; trap 'rm -rf "$D"' EXIT
step "читаем идентичность из работающего Plex (значения не печатаются)"
for k in "${KEYS[@]}"; do
  kubectl -n plex exec deploy/plex -c plex -- xmlstarlet sel -t -v "/Preferences/@$k" "/config/Library/Application Support/Plex Media Server/Preferences.xml" 2>/dev/null > "$D/$k"
  [ -s "$D/$k" ] || { echo "нет $k в Preferences.xml — Secret не обновлён" >&2; exit 1; }
done
step "Secret plex-identity"
kubectl -n plex create secret generic plex-identity --from-file="$D" --dry-run=client -o yaml | kubectl apply -f - | sed 's/^/   /'
