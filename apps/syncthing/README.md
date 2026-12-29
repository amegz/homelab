# Syncthing

**Устройство**
- Нода `nas`, namespace `syncthing`, pod-сеть.
- Синхронизация — hostPort 22000 (TCP и UDP/QUIC); локальное обнаружение выключено.
- GUI: `sync.example.com` (Gateway -> oauth2-proxy -> :8384); CiliumNetworkPolicy пускает в GUI только oauth2-proxy и сборщик метрик.
- Монтируются на запись только папки синхронизации из `tank`; процесс — uid/gid 1001.
- Состояние — `/var/lib/syncthing` на NVMe.

**Особенности**
- `config.xml` — затравка: копируется только при пустом состоянии. Пути папок в манифесте и в конфиге должны совпадать.
- Идентичность устройства — Secret по образцу `identity.example.yaml` (`identity.yaml`); без него создаётся новый ID.
