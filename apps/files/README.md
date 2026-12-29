# Файлы и SFTP

**Компоненты:** SFTPGo, pre-login hook (`hook/hook.py`, sidecar), haproxy (`sftp-edge`).

**Устройство**
- SFTPGo на `nas`: SFTP на hostPort 2222 и веб-клиент за Gateway (`files.example.com`, OIDC GitLab).
- haproxy на `n3` принимает 2222 и передаёт в SFTPGo с PROXY protocol v2 (сохраняется IP клиента).
- `tank` смонтирован на запись; состояние SFTPGo (SQLite, ключи хоста) — `/var/lib/sftpgo-state` на NVMe.

**Вход**
- Только ключи и OIDC, пароли отключены.
- Hook при каждом входе берёт ключи из `https://git.example.com/<имя>.keys`; пускаются только имена из `SFTP_USERS`.
- Админка SFTPGo — только через `kubectl -n files port-forward deploy/sftpgo 8081:8081` (секрет `sftpgo-admin`).

**Особенности**
- Процесс работает под root, чтобы менять файлы любых владельцев.
- Ключи хоста сохраняет `save-host-keys.sh` в `host-keys.yaml` (секрет); при пустом состоянии они возвращаются на место.
