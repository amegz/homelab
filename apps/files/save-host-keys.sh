#!/bin/bash
# Сохраняет ключи хоста работающего SFTPGo (id_rsa, id_ecdsa, id_ed25519) в apps/files/host-keys.yaml (Secret sftpgo-host-keys) — как apps/plex/save-identity.sh.
# Зачем: чистый редеплой (пустой /var/lib/sftpgo-state на NVMe nas) вернёт ТЕ ЖЕ ключи сервера, и у клиентов не будет «host key changed».
# initContainer `host-keys` в files.yaml.tmpl кладёт их в состояние, только если там ключа ещё нет (на живом сервере ничего не перетирается).
# СЕКРЕТ В GIT осознанно (приватная репа, как secrets-prod.yaml и plex identity). Запускать один раз после первой установки и если ключи пересозданы.
# Значения нигде не печатаются; на диске только во временном каталоге 0700 (удаляется) и в host-keys.yaml (режим 0600). После запуска — закоммитить host-keys.yaml.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
KEYS=(id_rsa id_ecdsa id_ed25519)
D="$(mktemp -d)"; chmod 700 "$D"; trap 'rm -rf "$D"' EXIT
step "читаем ключи хоста из работающего SFTPGo (значения не печатаются)"
for k in "${KEYS[@]}"; do
  kubectl -n files exec deploy/sftpgo -c sftpgo -- cat "/var/lib/sftpgo/$k" > "$D/$k" 2>/dev/null
  [ -s "$D/$k" ] || { echo "нет /var/lib/sftpgo/$k в поде — host-keys.yaml не обновлён" >&2; exit 1; }
done
step "apps/files/host-keys.yaml (Secret sftpgo-host-keys)"
OUT="$HERE/host-keys.yaml"
{
  echo "# Ключи хоста SFTPGo (files.example.com:2222): чистый редеплой возвращает тот же отпечаток сервера (initContainer host-keys в files.yaml.tmpl)."
  echo "# СЕКРЕТ В GIT осознанно (приватная репа). Обновление: apps/files/save-host-keys.sh. Применяет apps/files/install.sh."
  kubectl -n files create secret generic sftpgo-host-keys --from-file="$D" --dry-run=client -o yaml
} > "$OUT"
chmod 600 "$OUT"
echo "готово: $OUT ($(grep -c 'id_' "$OUT") ключа); закоммитить"
