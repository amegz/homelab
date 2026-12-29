# homelab: Kubernetes на Talos

Обезличенный снимок кода домашнего кластера: три ноды (control plane с почтой, GitLab, домашний NAS с Plex и ВМками).

Стек: Talos Linux, Cilium (Gateway API), Longhorn, cert-manager, CloudNativePG, VictoriaMetrics + Grafana, KubeVirt, Stalwart, GitLab, Immich, Syncthing, SFTPGo, ZFS.

| Каталог | Что там |
|---|---|
| `talos/` | конфиги ОС и установка нод |
| `kube/` | база кластера: сеть, хранилище, Gateway |
| `operators/` | операторы |
| `apps/` | приложения, у каждого свой `install.sh` |
| `lib/` | общие функции и шаблоны |
| `lab/` | лабораторные прогоны |
| `hetzner/` | Terraform |

Все домены (`example.com`), адреса (диапазоны из документации), ключи и токены заменены на примеры и плейсхолдеры `<...>`.
Это не готовый дистрибутив: перед использованием заполните `cluster.env` и секреты своими значениями. Часть ссылок в комментариях ведёт на документы, не вошедшие в снимок.
