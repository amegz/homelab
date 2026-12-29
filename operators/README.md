# operators — операторы кластера

Здесь ставятся только операторы и CRD; их ресурсы (базы, метрики, Grafana) лежат в `apps/`.

| Папка | Что |
|---|---|
| `prometheus-crds/` | только CRD `ServiceMonitor`/`PodMonitor`/`PrometheusRule`, без Prometheus |
| `cert-manager/` | сертификаты Let's Encrypt, HTTP-01 через Gateway `public` |
| `cnpg/` | CloudNativePG (PostgreSQL) и общий `PodMonitor` для всех кластеров |
| `victoria-metrics/` | оператор VictoriaMetrics, конвертирует объекты prometheus-operator |
| `grafana/` | grafana-operator |

## Особенности

- CRD Prometheus ставятся до Cilium, Longhorn, cert-manager и CNPG: их чарты создают `ServiceMonitor`/`PodMonitor`.
- Solver-поду cert-manager заданы tolerations: иначе на нодах с taint он остаётся `Pending` и сертификаты не продлеваются.
- Helm не обновляет CRD из `crds/` чарта, поэтому CRD grafana-operator применяются отдельно.
- Операторы VictoriaMetrics и Grafana работают на ноде `nas`.
