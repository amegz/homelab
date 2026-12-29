# Immich

**Компоненты:** immich-server, immich-machine-learning (OpenVINO, Intel GPU), Valkey, PostgreSQL с VectorChord (CNPG), CronJob «входящие».

**Устройство**
- Нода `nas`, namespace `immich`; `photo.example.com` через Gateway.
- Оригиналы — `tank/immich/storage`; миниатюры и модели — `/var/lib/immich` на NVMe; БД — `nas-local`.
- Вход — собственный OIDC Immich с GitLab (без oauth2-proxy, чтобы работало мобильное приложение).

**Установка**
1. Создать на `tank` каталоги `immich/storage` и `immich/import`.
2. `install.sh`; первый вход в веб создаёт администратора.
3. OIDC настраивается в веб-интерфейсе (настройки администратора, OAuth): issuer — адрес GitLab, redirect URI добавляется в OAuth-приложение GitLab.
4. Для «входящих»: создать API-ключ, положить в Secret `immich-api-key` (ключ `key`) и повторить `install.sh`.

**Особенности**
- CronJob `immich-inbox` каждые 10 минут загружает файлы из `immich/import` и удаляет успешно загруженные.
- Метрики собираются через отдельный IPv4-Service (экспортёр слушает только IPv4).
