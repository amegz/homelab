# Почта

**Компоненты:** Stalwart (SMTP, IMAP, JMAP), Bulwark Webmail, PostgreSQL `stalwart-db` (CNPG).

**Устройство**
- Нода `m` (`role=mail`), namespace `mail`.
- Порты 25, 465, 587, 143, 993 — Service `LoadBalancer` с `externalTrafficPolicy: Local` (виден IP клиента).
- Gateway: `m.example.com` -> Bulwark, `mail.example.com` -> Stalwart (JMAP, OAuth, страница пользователя), `mailadmin.example.com` -> oauth2-proxy -> админка Stalwart.
- Письма, индексы и настройки — в PostgreSQL (база `stalwart_v1`, том Longhorn). В `config.json` только подключение к БД.
- Сертификат самого Stalwart — `Certificate stalwart-tls` в namespace `mail`.

**Установка**
- `install.sh` — БД, Stalwart, порты, Bulwark, маршруты, начальная настройка (`stalwart-configure.py`; отключить — `CONFIGURE=0`).
- `admin-sso.sh` — oauth2-proxy и маршрут админки.
- `stalwart-metrics.sh` — экспорт Prometheus и PodMonitor.

**Особенности**
- Вход в админку двойной: GitLab на oauth2-proxy, затем учётная запись Stalwart (секрет `stalwart-admin`).
- `/admin` на `mail.example.com` перенаправляется на `mailadmin`.
- Ящики и пароли создаются в админке.
