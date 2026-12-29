# Панель ВМок

**Компоненты:** KubeVirt Manager, oauth2-proxy.

**Устройство**
- Нода `nas`; `vms.example.com` (Gateway -> oauth2-proxy -> панель).
- Своей авторизации у панели нет: CiliumNetworkPolicy пускает в неё только oauth2-proxy.
- RBAC урезан: чтение по кластеру, запись — в `vms` и каталог образов.

**Установка**
- Нужен [kubevirt](../kubevirt/).
- В GitLab создать OAuth-приложение (scopes `openid profile email`, redirect URI `https://vms.example.com/oauth2/callback`) и Secret `oauth2-proxy` в namespace `kubevirt-manager` (команда выводится `install.sh`). Этот секрет копируют остальные панели, redirect URI каждой добавляется в то же приложение.
