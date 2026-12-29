#!/bin/bash
# Файловый менеджер и SFTP для tank: SFTPGo на nas (+ pre-login hook с ключами из GitLab) и TCP-вход haproxy на n3.
# Нужны: нода nas Ready с tank в /var/mnt/tank; apps/kubevirt-manager (OAuth-секрет GitLab); apps/zfs-tools желателен (снимки — защита от ошибок при записи).
# Порядок: ns -> секрет OIDC (копия) -> секрет админа SFTPGo (генерируется, не печатается) -> ConfigMap'ы -> SFTPGo + haproxy -> [DNS есть?] сертификат + листенер Gateway + маршрут.
# Перед веб-частью владелец делает: DNS $FILES_FQDN (CNAME на home.example.com) и в OAuth-приложении GitLab redirect URI https://$FILES_FQDN/web/oidc/redirect. Без DNS установщик ставит всё, кроме веб-маршрута (SFTP работает), повторный запуск добавит остальное.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"; . "$ROOT/lib/sso.sh"
sso_require_group
step "namespace files (privileged: hostPath tank на запись, hostPort $SFTP_PORT)"
ensure_ns files pod-security.kubernetes.io/enforce=privileged
sso_secret files
if [ "$DRY" != 1 ] && ! kubectl -n files get secret sftpgo-admin >/dev/null 2>&1; then
  step "секрет sftpgo-admin (пароль админа SFTPGo генерируется; не печатается)"
  kubectl -n files create secret generic sftpgo-admin --from-literal=username=admin --from-literal=password="$(openssl rand -base64 24 | tr -d '/+=\n' | cut -c1-28)" >/dev/null
fi
if [ -f "$HERE/host-keys.yaml" ]; then
  step "ключи хоста SFTPGo (Secret sftpgo-host-keys из host-keys.yaml; первый раз файл создаёт save-host-keys.sh)"
  kubectl apply "${KDRY[@]}" -f "$HERE/host-keys.yaml" >/dev/null
else
  echo "нет apps/files/host-keys.yaml: SFTPGo создаст ключи хоста сам; после установки запустить apps/files/save-host-keys.sh и закоммитить файл"
fi
step "конфиги: SFTPGo (sftpgo.json), hook (hook.py), haproxy"
kubectl -n files create configmap sftpgo-config --from-file=sftpgo.json="$(render "$HERE/sftpgo.json.tmpl")" --dry-run=client -o yaml | kubectl apply "${KDRY[@]}" -f - >/dev/null
kubectl -n files create configmap sftpgo-hook --from-file=hook.py="$HERE/hook/hook.py" --dry-run=client -o yaml | kubectl apply "${KDRY[@]}" -f - >/dev/null
kubectl -n files create configmap sftp-edge-config --from-file=haproxy.cfg="$HERE/haproxy.cfg" --dry-run=client -o yaml | kubectl apply "${KDRY[@]}" -f - >/dev/null
step "SFTPGo (nas) + hook, haproxy (n3), Service"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/files.yaml.tmpl")" 2>&1 | grep -v "would violate PodSecurity" || true
if [ "$DRY" != 1 ]; then
  kubectl -n files rollout status deploy/sftpgo --timeout=300s
  kubectl -n files rollout status deploy/sftp-edge --timeout=180s
fi
if [ -z "$(dig +short @1.1.1.1 "$FILES_FQDN" 2>/dev/null)" ]; then
  echo "DNS $FILES_FQDN не резолвится (нужен CNAME на home.example.com): сертификат, листенер и веб-маршрут пропущены — SFTP уже работает (:$SFTP_PORT). Повторить после DNS."
  exit 0
fi
sso_publish files-example-com
step "веб-маршрут https://$FILES_FQDN"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/routes.yaml.tmpl")" >/dev/null
step "готово: https://$FILES_FQDN (OIDC GitLab, redirect URI https://$FILES_FQDN/web/oidc/redirect), sftp -P $SFTP_PORT <имя-в-GitLab>@$FILES_FQDN"
