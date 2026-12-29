# Plex

**Компоненты:** Plex Media Server, plex-exporter.

**Устройство**
- Нода `nas`, namespace `plex`, обычная pod-сеть.
- Снаружи — `plex.example.com` через Gateway; в LAN — hostPort 24400.
- Медиа — `tank` только на чтение; конфиг и БД — `/var/lib/plex-config` на NVMe; транскод-кэш — `emptyDir`.
- Аппаратный транскодинг через `/dev/dri` (контейнер privileged), нужен Plex Pass.

**Особенности**
- hostNetwork не используется (см. cilium/cilium#49739).
- Настройки из ConfigMap `plex-prefs` накладываются на `Preferences.xml` при каждом старте; после правки — `kubectl -n plex rollout restart deploy/plex`.
- Без смонтированного `tank` под не стартует.
- Идентичность сервера — Secret `plex-identity` (`save-identity.sh` или образец `identity.example.yaml`); первый раз можно через `PLEX_CLAIM`.
