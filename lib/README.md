# lib — общий код установщиков

## common.sh

Подключается первым в каждом `install.sh`: загружает `cluster.env`, задаёт `KUBECONFIG` (по умолчанию `talos/_out/kubeconfig`).

- `DRY=1` — только проверка на сервере (`--dry-run=server`), для уже установленного кластера;
- `render` — подставляет переменные `cluster.env` в `*.tmpl`, результат в `talos/_out/rendered/`; падает, если остались `${…}`;
- `helm_install`, `ensure_ns`, `kwait`, `step`.

## sso.sh и oauth2-proxy.yaml.tmpl

Веб-панель без своей авторизации ставится за oauth2-proxy с входом через GitLab; допускаются только члены группы `SSO_GITLAB_GROUP` (пустое значение — ошибка).

Секрет `oauth2-proxy` в git не хранится: создаётся в namespace `kubevirt-manager` и копируется в остальные (`sso_secret`).

Новая панель: DNS-запись, redirect URI `https://<имя>/oauth2/callback` в OAuth-приложении GitLab, листенер и `Certificate` в `kube/gateway/gateway.yaml`, свой `HTTPRoute`, ссылка в `apps/home`.
Пример использования — `kube/panels/install.sh`.
