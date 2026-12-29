#!/usr/bin/env python3
"""pre-login hook для SFTPGo (HTTP): пользователи и их SSH-ключи берутся из GitLab.

SFTPGo вызывает хук (POST /hook?login_method=…&ip=…&protocol=…, тело — JSON пользователя из БД, id=0 если его нет) перед КАЖДЫМ входом:
по ключу (SSH), через OIDC (веб, протокол OIDC), в веб-клиенте. Ответ: 200 + JSON пользователя = создать/обновить и продолжить вход;
204 = ничего не менять; любой другой код = вход запрещён.

Правила:
  * пускаем только имена из ALLOWED_USERS (члены группы GitLab `homelab`, список ведёт cluster.env: SFTP_USERS) — остальным 403;
  * ключи = публичный адрес KEYS_URL (https://git.example.com/<имя>.keys), берутся при каждом входе: добавили/удалили ключ в GitLab — действует сразу;
  * GitLab недоступен: у существующего пользователя остаются сохранённые ключи (204), у нового создаётся учётка без ключей (веб через OIDC работает);
  * вход по паролю, keyboard-interactive и составные методы запрещены (filters.denied_login_methods), FTP/DAV отключены; остаётся publickey и OIDC;
  * доступ — весь HOME_DIR (tank) на запись; файлы создаются от root (uid/gid 0 = «без смены владельца», SFTPGo работает под root).
Ключи в логи не пишутся.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ALLOWED = set(os.environ.get("ALLOWED_USERS", "").split())
KEYS_URL = os.environ["KEYS_URL"]                       # шаблон с {user}, например https://git.example.com/{user}.keys
HOME_DIR = os.environ.get("HOME_DIR", "/tank")
UID = int(os.environ.get("USER_UID", "0"))
GID = int(os.environ.get("USER_GID", "0"))
LISTEN = (os.environ.get("LISTEN_ADDR", "127.0.0.1"), int(os.environ.get("LISTEN_PORT", "8099")))
NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
KEY_PREFIXES = ("ssh-ed25519 ", "ssh-rsa ", "ecdsa-sha2-", "sk-ssh-ed25519@", "sk-ecdsa-sha2-")
DENIED_LOGIN = ["password", "password-over-SSH", "keyboard-interactive", "publickey+password",
                "publickey+keyboard-interactive", "TLSCertificate", "TLSCertificate+password"]
DENIED_PROTOCOLS = ["FTP", "DAV"]


def log(**kw):
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def fetch_keys(user):
    """Список публичных ключей пользователя из GitLab; None при ошибке сети/ответа."""
    url = KEYS_URL.format(user=urllib.parse.quote(user, safe=""))
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            text = r.read(1 << 20).decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, ValueError) as e:
        log(event="keys_fetch_failed", user=user, error=str(e)[:200])
        return None
    keys = []
    for line in text.splitlines():
        line = " ".join(line.split())
        if line.startswith(KEY_PREFIXES) and line not in keys:
            keys.append(line)
    return keys


def desired(user, keys):
    return {
        "status": 1,
        "username": user,
        "description": "GitLab (группа homelab), создан pre-login hook",
        "home_dir": HOME_DIR,
        "uid": UID,
        "gid": GID,
        "permissions": {"/": ["*"]},
        "public_keys": keys,
        "filters": {"denied_login_methods": DENIED_LOGIN, "denied_protocols": DENIED_PROTOCOLS},
        "filesystem": {"provider": 0},
    }


def same(existing, want):
    f = existing.get("filters") or {}
    return (existing.get("status") == 1
            and existing.get("home_dir") == want["home_dir"]
            and existing.get("uid", 0) == want["uid"] and existing.get("gid", 0) == want["gid"]
            and existing.get("permissions") == want["permissions"]
            and sorted(existing.get("public_keys") or []) == sorted(want["public_keys"])
            and sorted(f.get("denied_login_methods") or []) == sorted(DENIED_LOGIN)
            and sorted(f.get("denied_protocols") or []) == sorted(DENIED_PROTOCOLS))


def decide(body, q):
    """-> (код, JSON-ответ или None)."""
    user = body.get("username", "")
    meta = dict(user=user, protocol=q.get("protocol", [""])[0], method=q.get("login_method", [""])[0], ip=q.get("ip", [""])[0])
    if not NAME_RE.match(user) or user not in ALLOWED:
        log(event="denied", reason="not_in_allowed_users", **meta)
        return 403, None
    existing = body if body.get("id") else None
    keys = fetch_keys(user)
    if keys is None:
        if existing:
            log(event="keep", reason="gitlab_unreachable", **meta)
            return 204, None
        keys = []
    want = desired(user, keys)
    if existing and same(existing, want):
        log(event="ok", keys=len(keys), **meta)
        return 204, None
    log(event="update" if existing else "create", keys=len(keys), **meta)
    return 200, want


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload=None):
        data = json.dumps(payload).encode() if payload is not None else b""
        self.send_response(code)
        if data:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200 if self.path == "/healthz" else 404, {"ok": True} if self.path == "/healthz" else None)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if u.path != "/hook":
            return self._send(404)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            code, payload = decide(body, urllib.parse.parse_qs(u.query))
        except Exception as e:      # любая ошибка = вход запрещён (SFTPGo так и трактует не-200/204); 403, а не 5xx: на 5xx клиент SFTPGo повторяет запрос с паузами
            log(event="error", error=repr(e)[:200])
            code, payload = 403, None
        self._send(code, payload)

    def log_message(self, *a):      # свои логи выше; стандартный access-log не нужен
        pass


if __name__ == "__main__":
    if not ALLOWED:
        sys.exit("ALLOWED_USERS пуст: без списка хук пустил бы никого (или не должен стартовать)")
    log(event="start", listen=f"{LISTEN[0]}:{LISTEN[1]}", users=sorted(ALLOWED), home=HOME_DIR)
    ThreadingHTTPServer(LISTEN, Handler).serve_forever()
