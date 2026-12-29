# Приложения

Ноды: `m` (control plane, `role=mail`), `n3` (`role=git`), `nas` (домашний, `role=home`, пул ZFS `tank`). Размещение задаётся `nodeSelector` и toleration.
Внешний HTTPS — общий Gateway `public` (namespace `gateway`, `kube/gateway`): там же слушатели и сертификаты. Панели без своей авторизации закрыты oauth2-proxy (`lib/sso.sh`, вход через GitLab).
Установка: `./apps/<каталог>/install.sh` (проверка на сервере — `DRY=1`); версии и адреса — `cluster.env`.

| Каталог | Назначение | Нода | Вход | Хранение |
|---|---|---|---|---|
| [mail](mail/) | Почта: Stalwart, веб-почта Bulwark | m | LoadBalancer (почтовые порты), Gateway | PostgreSQL (CNPG), Longhorn |
| [git](git/) | GitLab и реестр образов | n3 | Gateway, SSH :22 (LoadBalancer) | Longhorn, PostgreSQL (CNPG) |
| [monitoring](monitoring/) | VictoriaMetrics, Grafana, алерты | nas (сборщики — и на других) | Gateway, OIDC GitLab | nas-local |
| [home](home/) | Страница-оглавление сервисов | nas | oauth2-proxy | ConfigMap |
| [files](files/) | SFTP и файловый веб-менеджер (SFTPGo) | nas + n3 | SFTP 2222, Gateway | tank, hostPath |
| [syncthing](syncthing/) | Синхронизация папок | nas | hostPort 22000, oauth2-proxy (GUI) | tank, hostPath |
| [plex](plex/) | Медиасервер | nas | Gateway, hostPort 24400 | tank (чтение), hostPath |
| [immich](immich/) | Фото и видео | nas | Gateway, OIDC GitLab | tank, hostPath, PostgreSQL |
| [zfs-tools](zfs-tools/) | Утилиты, снимки и метрики ZFS | nas | `kubectl exec` | tank |
| [kubevirt](kubevirt/) | Виртуальные машины | nas | `virtctl` | nas-local |
| [kubevirt-manager](kubevirt-manager/) | Веб-панель ВМок | nas | oauth2-proxy | — |
| [cluster-report](cluster-report/) | Недельный отчёт о кластере в Telegram | nas | — | ConfigMap |
| [version-watch](version-watch/) | Недельная проверка версий ПО | nas | — | ConfigMap |

Дашборды и алерты лежат рядом с приложением: `dashboards.py` генерирует `dashboards.yaml` и `alerts.yaml` ([правила](monitoring/dashgen/README.md)).

Общий OAuth-секрет `oauth2-proxy` создаётся вручную в namespace `kubevirt-manager` (см. [kubevirt-manager](kubevirt-manager/)), остальные приложения копируют его.
Секреты в репозиторий не входят; образцы — `*.example.yaml`.
