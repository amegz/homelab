#!/usr/bin/env python3
"""Идемпотентная начальная настройка Stalwart 1.x (с 12.11; была под 0.16) через JMAP API (`x:<Object>/get|set`).
В 1.x: Http.useXForwarded заменён на clientIpSource+forwardedHops, у OAuthClient появились scopes, OidcProvider.requireClientRegistration убран
(v1 сам отвергает незарегистрированные client_id). После миграции из 0.16 настройки уже в БД — скрипт нужен для чистой установки.
Запуск (port-forward на 18080 должен работать):
  kubectl -n mail port-forward svc/stalwart 18080:8080 &
  STALWART_CRED=$(kubectl -n mail get secret stalwart-admin -o jsonpath='{.data.recovery-admin}' | base64 -d) python3 -I apps/mail/stalwart-configure.py
Делает: tracer в консоль, сертификат из /run/secrets/tls (cert-manager), домены, SystemSettings, доп. слушатели 587/143,
веб за Gateway (clientIpSource), автобан (сроки), AllowedIp (ALLOWED_IPS="a,b"), OAuth-клиент Bulwark (с scopes).
Ящики и пароли здесь НЕ создаются (см. отдельный скрипт миграции)."""
import base64, json, os, sys, urllib.request

URL = os.environ.get("STALWART_URL", "http://127.0.0.1:18080/jmap")
CRED = os.environ["STALWART_CRED"]
HOST = "m.example.com"
DOMAINS = ["example.com", "example.org", "example.net"]
USING = ["urn:ietf:params:jmap:core", "urn:stalwart:jmap"]


def call(calls):
    req = urllib.request.Request(URL, json.dumps({"using": USING, "methodCalls": calls}).encode(), {
        "content-type": "application/json",
        "authorization": "Basic " + base64.b64encode(CRED.encode()).decode()})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.load(r)["methodResponses"]
    for name, body, _ in out:
        if name == "error" or body.get("notCreated") or body.get("notUpdated") or body.get("notDestroyed"):
            sys.exit("ОШИБКА %s: %s" % (name, json.dumps(body, ensure_ascii=False)))
    return out


def get(obj):
    return call([["x:%s/get" % obj, {}, "g"]])[0][1]["list"]


def created_id(resp, key="n"):
    return resp[0][1]["created"][key]["id"]


# 1. Tracer: лог в консоль (файловый /var/log/stalwart в контейнере недоступен)
tracers = get("Tracer")
if not any(t["@type"] == "Stdout" for t in tracers):
    call([["x:Tracer/set", {"create": {"n": {"@type": "Stdout", "enable": True, "level": "info", "buffered": False,
                                              "ansi": False, "multiline": False}},
                           "destroy": [t["id"] for t in tracers if t["@type"] == "Log"]}, "t"]])
    print("tracer: Stdout")

# 2. Сертификат из файлов, смонтированных из Secret cert-manager
certs = get("Certificate")
if certs:
    cert_id = certs[0]["id"]
else:
    r = call([["x:Certificate/set", {"create": {"n": {
        "certificate": {"@type": "File", "filePath": "/run/secrets/tls/tls.crt"},
        "privateKey": {"@type": "File", "filePath": "/run/secrets/tls/tls.key"}}}}, "c"]])
    cert_id = created_id(r)
    print("certificate:", cert_id)

# 3. Домены (DNS правим руками на DNS-провайдере, сертификат — внешний, DKIM — автоматический)
have = {d["name"]: d["id"] for d in get("Domain")}
for name in DOMAINS:
    if name not in have:
        r = call([["x:Domain/set", {"create": {"n": {
            "name": name, "aliases": {},
            "certificateManagement": {"@type": "Manual"},
            "dkimManagement": {"@type": "Automatic"},
            "dnsManagement": {"@type": "Manual"},
            "subAddressing": {"@type": "Enabled"}}}}, "d"]])
        have[name] = created_id(r)
        print("domain:", name, have[name])

# 4. SystemSettings
call([["x:SystemSettings/set", {"update": {"singleton": {
    "defaultHostname": HOST, "defaultDomainId": have[DOMAINS[0]], "defaultCertificateId": cert_id}}}, "s"]])
print("system settings: hostname", HOST)

# 5. Слушатели 587 (submission, STARTTLS) и 143 (IMAP, STARTTLS) — для совместимости с клиентами Carbonio
names = {l["name"] for l in get("NetworkListener")}
for name, proto, port in (("submission", "smtp", 587), ("imap", "imap", 143)):
    if name not in names:
        call([["x:NetworkListener/set", {"create": {"n": {
            "name": name, "protocol": proto, "bind": {"[::]:%d" % port: True},
            "useTls": True, "tlsImplicit": False}}}, "l"]])
        print("listener:", name, port)

# 6. Веб за Gateway: реальный IP клиента из X-Forwarded-For (иначе автобан и лимиты сработают на IP ноды сразу для всех)
# usePermissiveCors: Bulwark (m.example.com) ходит в JMAP на другой origin (mail.example.com), без CORS браузер блокирует запросы
call([["x:Http/set", {"update": {"singleton": {"clientIpSource": "xForwardedFor", "forwardedHops": 1, "usePermissiveCors": True}}}, "h"]])
print("http: clientIpSource=xForwardedFor (1 прокси — Envoy Gateway), usePermissiveCors")

# 7. Автобан: сроки (по умолчанию не заданы => баны вечные)
DAY = 86400000
call([["x:Security/set", {"update": {"singleton": {
    "authBanPeriod": DAY, "loiterBanPeriod": DAY, "abuseBanPeriod": 7 * DAY, "scanBanPeriod": 7 * DAY}}}, "b"]])
print("security: сроки банов заданы")

# 8. AllowedIp: сеть подов (Bulwark и внутренние клиенты) + адреса из ALLOWED_IPS (например домашний)
wanted = ["10.244.0.0/16"] + [a.strip() for a in os.environ.get("ALLOWED_IPS", "").split(",") if a.strip()]
have_ip = {a["address"] for a in get("AllowedIp")}
for addr in wanted:
    if addr not in have_ip:
        call([["x:AllowedIp/set", {"create": {"n": {"address": addr, "reason": "installer"}}}, "a"]])
        print("allowed ip:", addr)

# 9. OAuth-клиент Bulwark (публичный, PKCE): redirect URI — по одному на язык интерфейса, точное совпадение
LOCALES = ["en", "ru", "uk", "de", "fr", "es", "it", "pl", "pt", "nl", "lv", "sk", "ja", "ko", "zh", "he", "fa", "mn"]
URIS = ["https://m.example.com/%s/auth/callback" % l for l in LOCALES]
clients = get("OAuthClient")
if not any(c["clientId"] == "bulwark" for c in clients):
    call([["x:OAuthClient/set", {"create": {"n": {"clientId": "bulwark", "description": "Bulwark Webmail (m.example.com)",
        "scopes": {"mail": True, "contacts": True, "calendars": True, "files": True},   # 1.x: без scopes клиент получает только вход
        "redirectUris": {u: True for u in URIS}}}}, "o"]])
    print("oauth client: bulwark")

# 9б. Админка за oauth2-proxy на mailadmin.example.com: в 1.x WebUI признаётся «своим» только на хосте публичного URL (mail.example.com), на другом хосте
#     вход падает с «Client metadata documents are disabled». Лечится клиентом OAuth с URL документа WebUI + scope full (создаёт только суперпользователь)
#     и запросом full со стороны WebUI (Application.oauthScopes). Документация: stalw.art/docs/management/applications/ (раздел про доверенные хосты).
ADMIN_CID = "https://mailadmin.example.com/admin/oauth-client.json"
FULL = "urn:stalwart:oauth:scope:full"
if not any(c["clientId"] == ADMIN_CID for c in get("OAuthClient")):
    call([["x:OAuthClient/set", {"create": {"n": {"clientId": ADMIN_CID, "description": "Stalwart WebUI (mailadmin.example.com, за oauth2-proxy)",
        "redirectUris": {"https://mailadmin.example.com/admin/oauth/callback": True},
        "postLogoutRedirectUris": {"https://mailadmin.example.com/admin/login": True}, "scopes": {"full": True}}}}, "oa"]])
    print("oauth client: webui на mailadmin")
webui = get("Application")[0]
if FULL not in (webui.get("oauthScopes") or {}):
    call([["x:Application/set", {"update": {webui["id"]: {"oauthScopes": {FULL: True}}}}, "ap"]])
    print("application: oauthScopes += full (WebUI подхватит только после перезапуска Stalwart: kubectl -n mail rollout restart deploy/stalwart; ReloadSettings не хватает)")

# 10. Исходящая доставка: v6ThenV4 (у 2001:db8:2:1::2 есть PTR и ip6 в SPF).
#     OUTBOUND_V4_ONLY=1 -> v4Only (если с IPv6 начнутся проблемы с репутацией).
strategy = "v4Only" if os.environ.get("OUTBOUND_V4_ONLY") == "1" else "v6ThenV4"
for r in get("MtaRoute"):
    if r["@type"] == "Mx" and r.get("ipLookupStrategy") != strategy:
        call([["x:MtaRoute/set", {"update": {r["id"]: {"ipLookupStrategy": strategy}}}, "r"]])
        print("mta route %s: ipLookupStrategy = %s" % (r["name"], strategy))
print("готово; применить изменения слушателей/настроек: kubectl -n mail rollout restart deploy/stalwart")
