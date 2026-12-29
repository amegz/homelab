# Страница-оглавление

**Компоненты:** nginx (без root) с `index.html` из ConfigMap, oauth2-proxy.

**Устройство**
- Нода `nas`, namespace `home`; адрес `home.example.com` (Gateway -> oauth2-proxy -> nginx).
- CiliumNetworkPolicy пускает в nginx только oauth2-proxy.

**Особенности**
- Новый сервис — строка в таблице `index.html` (русский текст в разметке, английский в `data-en`) и повторный `install.sh`; под подхватывает файл без перезапуска.
