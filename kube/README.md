# kube — базовые компоненты кластера

Каждая папка — компонент с идемпотентным `install.sh`; общий порядок задаёт `../install.sh`.

| Папка | Что |
|---|---|
| `gateway-api/` | CRD Gateway API |
| `cilium/` | CNI вместо kube-proxy: dual-stack, VXLAN поверх IPv6, WireGuard, Gateway API, Hubble, пулы LB IPAM |
| `longhorn/` | блочные тома: `longhorn` (одна реплика рядом с подом) и `longhorn-replicated` (две) |
| `metrics-server/` | `kubectl top` |
| `gateway/` | общий Gateway `public`, сертификаты, редирект 80 → 443 |
| `panels/` | Longhorn UI и Hubble UI за oauth2-proxy (ставится отдельно) |
| `dashboards/` | дашборды и алерты Grafana по нодам, подам и control plane |

## Ключевые решения

- **Один Gateway в namespace `gateway`.** Envoy работает на hostNetwork, порт 443 на ноде один, поэтому все листенеры и их `Certificate` собраны в `gateway/gateway.yaml`, а `HTTPRoute` лежат у приложений.
- **Сертификат раньше листенера:** без секрета листенер не поднимется.
- **Cilium читает настройки при старте агента:** после изменения значений агентов нужно перезапустить.
- **Туннель по IPv6:** у домашней ноды нет входящего IPv4.
- **Сетевые политики — только `CiliumNetworkPolicy`.**
- **Реплики Longhorn между площадками** не используются для активных данных: запись ждёт RTT.
- `cni.exclusive=false` нужен для Multus; на `nas` внешнее устройство Cilium задано явно (`br0`), мост автоопределением не выбирается.

`dashboards.yaml` и `alerts.yaml` генерируются соседним `dashboards.py` (библиотека `apps/monitoring/dashgen`), применяет `apps/monitoring/dashboards.sh`.
