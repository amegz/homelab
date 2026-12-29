#!/usr/bin/env python3
"""Проверка версий ПО кластера: что вышло нового (major/minor/patch) и текст релизов. Только стандартная библиотека.

Вход:  cluster.env (текущие версии), watchlist.json (что и где смотреть), state.json (что уже сообщали: {"reported": {id: версия}}).
Выход: digest.txt — текст для модели (ТОЛЬКО новые релизы с changelog и подсказками), result.json — для run.sh (что запомнить, что ждёт обновления, ошибки: их в отчёт добавляет сам скрипт).
Модель САМА версии не сравнивает и в сеть не ходит: «вышло ли новое» решает этот скрипт, модель только объясняет по тексту релизов.
Патчи (1.2.3 -> 1.2.4) тоже в отчёте, но короче: тексты последних до трёх патчей, по 1500 символов.
Переменные: GITHUB_TOKEN (необязательно: лимит GitHub без токена 60 запросов/час, нам хватает ~40), VW_CACHE_DIR (только для отладки: кеш ответов).
"""
import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request

UA = "homelab-version-watch/1 (+home cluster)"
NOTES_CAP = 3500          # символов текста одного релиза
GROUPS_CAP = 2            # сколько последних новых минорных линий разбирать у компонента
PATCH_CAP = 3             # сколько последних патчей разбирать у компонента
PATCH_NOTES_CAP = 1500    # символов текста одного патча
_RAW = {}                 # кеш скачанных файлов CHANGELOG
DEFAULT_TAG = r"^v?(\d+(?:\.\d+)+)$"


def get(url, headers=None, timeout=30):
    cache = os.environ.get("VW_CACHE_DIR")
    path = os.path.join(cache, hashlib.sha1(url.encode()).hexdigest()) if cache else None
    if path and os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))
    h = {"User-Agent": UA, "Accept": "application/json"}
    if "api.github.com" in url:
        h["Accept"] = "application/vnd.github+json"
        if os.environ.get("GITHUB_TOKEN"):
            h["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    h.update(headers or {})
    with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
        data = json.load(r)
    if path:
        os.makedirs(cache, exist_ok=True)
        json.dump(data, open(path, "w", encoding="utf-8"))
    return data


def parse_env(path):
    env = {}
    for line in open(path, encoding="utf-8"):
        m = re.match(r"^([A-Z0-9_]+)=(\"[^\"]*\"|'[^']*'|[^\s#]*)", line)
        if m:
            env[m.group(1)] = m.group(2).strip("\"'")
    return env


def vtuple(s, regex=None):
    """'v1.20.4' / '1.43.5.11079-b3b13e506' / '18.6-1.1.1' (по regex) -> (1, 20, 4)."""
    if regex:
        m = re.search(regex, s)
        if not m:
            return None
        s = m.group(1)
    m = re.search(r"\d+(?:\.\d+)*", s)
    return tuple(int(x) for x in m.group(0).split(".")) if m else None


def pad(t, n=3):
    return tuple(t) + (0,) * (n - len(t))


def bump(cur, new, patch_is_minor=False):
    c, n = pad(cur), pad(new)
    if n <= c:
        return None
    if n[0] != c[0]:
        return "major"
    if n[1] != c[1]:
        return "minor"
    return "minor" if patch_is_minor else "patch"


def line_key(t, patch_is_minor=False):
    """Минорная линия: (major, minor) или (major, minor, patch) для patch_is_minor."""
    t = pad(t)
    return t[:3] if patch_is_minor else t[:2]


def clean(text, cap=NOTES_CAP):
    text = re.sub(r"<!--.*?-->", "", text or "", flags=re.S)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)             # картинки
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return (text[:cap] + "\n…(текст релиза обрезан)") if len(text) > cap else (text or "(описание релиза пустое)")


def changelog_section(repo, ch, ver):
    """Раздел «# v<ver>» из файла CHANGELOG в репозитории (у Kubernetes описание релиза на GitHub — лишь ссылка); без блока «## Downloads…»."""
    parts = ver.split(".")
    path = ch["path"].format(major=parts[0], minor=parts[1])
    url = f"https://raw.githubusercontent.com/{repo}/{ch.get('branch', 'master')}/{path}"
    if url not in _RAW:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            _RAW[url] = urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            _RAW[url] = ""
    out, inside, skip = [], False, False
    for ln in _RAW[url].split("\n"):
        if ln.strip() == f"# v{ver}":
            inside = True
            continue
        if not inside:
            continue
        if ln.startswith("# v"):
            break
        if ln.startswith("## "):
            skip = ln.startswith("## Downloads")
        if not skip:
            out.append(ln)
    return "\n".join(out).strip()


# ---------------------------------------------------------------- источники: каждый возвращает список релизов
# {"v": tuple, "ver": "1.2.3", "url": ссылка, "notes": функция -> текст}

def github_notes(src, body, ver):
    ch = src.get("changelog")
    if ch:
        text = changelog_section(src["repo"], ch, ver)
        if text:
            return text
    return body


def src_github(src, item):
    rx = re.compile(src.get("tag_regex", DEFAULT_TAG))
    rels = get(f"https://api.github.com/repos/{src['repo']}/releases?per_page=100")
    out = []
    if rels:
        for r in rels:
            if r.get("draft") or r.get("prerelease"):
                continue
            m = rx.match(r["tag_name"])
            v = vtuple(m.group(1)) if m else None
            if v:
                out.append({"v": v, "ver": m.group(1), "url": r["html_url"], "notes": (lambda cur=None, r=r, ver=m.group(1): github_notes(src, r.get("body") or "", ver))})
        return out
    # нет «релизов» — только теги
    for t in get(f"https://api.github.com/repos/{src['repo']}/tags?per_page=100"):
        m = rx.match(t["name"])
        v = vtuple(m.group(1)) if m else None
        if v:
            url = f"https://github.com/{src['repo']}/releases/tag/{t['name']}"
            out.append({"v": v, "ver": m.group(1), "url": url, "notes": (lambda cur=None: "")})
    return out


def github_release_body(n, base, ver):
    app = ""
    if "{app_version}" in n["tag"]:
        app = (get(f"{base}/{ver}").get("app_version") or "").lstrip("v")
    tag = n["tag"].format(version=ver, app_version=app)
    try:
        return get(f"https://api.github.com/repos/{n['github']}/releases/tags/{tag}").get("body") or ""
    except urllib.error.HTTPError:
        return ""


def readme_upgrade(repo, path, major):
    """Раздел README чарта про переход на major (заголовки вида «Upgrading to v9.0.0», «4.x to 5.x», «To 11.0.0»)."""
    try:
        req = urllib.request.Request(f"https://raw.githubusercontent.com/{repo}/main/{path}", headers={"User-Agent": UA})
        text = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return ""
    lines, out, level = text.split("\n"), [], None
    pat = re.compile(rf"(?i)\bto\s+v?{major}(?:\.|\b)")
    for ln in lines:
        m = re.match(r"^(#{1,6})\s+(.*)", ln)
        if level is None:
            if m and pat.search(m.group(2)):
                level, out = len(m.group(1)), [ln]
        else:
            if m and len(m.group(1)) <= level:
                break
            out.append(ln)
    return "\n".join(out).strip()


def src_helm(src, item):
    base = f"https://artifacthub.io/api/v1/packages/helm/{src['repo']}/{src['chart']}"
    pkg = get(base)
    out = []
    for av in pkg.get("available_versions", []):
        if av.get("prerelease"):
            continue
        v = vtuple(av["version"])
        if not v:
            continue

        def notes(cur=None, ver=av["version"], v=v):
            n = src.get("notes") or {}
            parts = []
            if n.get("readme") and cur and v[0] > cur[0]:
                sec = readme_upgrade(n["github"], n["readme"].format(chart=src["chart"]), v[0])
                if sec:
                    parts.append("Раздел «Upgrading» из README чарта:\n" + sec)
            if not parts and not n.get("readme") and n.get("github"):
                body = github_release_body(n, base, ver)
                if body:
                    parts.append(body)
            if not parts:
                ch = get(f"{base}/{ver}").get("changes") or []
                if ch:
                    parts.append("\n".join("- " + (c.get("description") or "") for c in ch))
            if not parts and n.get("github") and not n.get("readme"):
                parts.append(github_release_body(n, base, ver))   # у чартов prometheus-community тут лишь общий список PR — не берём
            return "\n\n".join(p for p in parts if p)

        link = f"https://artifacthub.io/packages/helm/{src['repo']}/{src['chart']}/{av['version']}"
        out.append({"v": v, "ver": av["version"], "url": link, "notes": notes})
    return out


def src_docker_tags(src, item):
    rx = re.compile(src["tag_regex"])
    data = get(f"https://hub.docker.com/v2/repositories/{src['image']}/tags?page_size=100&ordering=last_updated")
    out = []
    for t in data.get("results", []):
        m = rx.match(t["name"])
        v = vtuple(m.group(1)) if m else None
        if v:
            out.append({"v": v, "ver": t["name"], "url": item.get("link", ""), "notes": (lambda cur=None: "")})
    return out


def src_plex(src, item):
    d = get("https://plex.tv/api/downloads/5.json")["computer"]["Linux"]
    v = vtuple(d["version"])

    def notes(cur=None):
        return "Добавлено:\n" + (d.get("items_added") or "") + "\n\nИсправлено:\n" + (d.get("items_fixed") or "")
    return [{"v": v, "ver": d["version"], "url": item.get("link", ""), "notes": notes}]


SOURCES = {"github": src_github, "helm": src_helm, "docker_tags": src_docker_tags, "plex": src_plex}


# ---------------------------------------------------------------- основная логика

def check_item(item, env):
    cur_raw = env.get(item["env"])
    if not cur_raw:
        raise ValueError(f"нет {item['env']} в cluster.env")
    cur = vtuple(cur_raw, item.get("current_regex"))
    if not cur:
        raise ValueError(f"не разобрана версия {cur_raw!r}")
    pim = bool(item.get("patch_is_minor"))
    rels = SOURCES[item["source"]["type"]](item["source"], item)
    if not rels:
        raise ValueError("источник не вернул релизов")
    latest = max(rels, key=lambda r: r["v"])
    level = bump(cur, latest["v"], pim)
    res = {"id": item["id"], "name": item["name"], "env": item["env"], "current": cur_raw, "latest": latest["ver"],
           "bump": level, "hint": item.get("hint", ""), "link": latest["url"] or item.get("link", ""), "notes": []}
    if level in ("major", "minor"):
        # по одному релизу (самому раннему) из каждой новой минорной линии: именно там описаны изменения линии
        groups = {}
        for r in rels:
            if r["v"] > pad(cur) and line_key(r["v"], pim) != line_key(cur, pim):
                k = line_key(r["v"], pim)
                if k not in groups or r["v"] < groups[k]["v"]:
                    groups[k] = r
        for k in sorted(groups, reverse=True)[:GROUPS_CAP]:
            r = groups[k]
            try:
                text = clean(r["notes"](cur))
            except Exception as e:  # noqa: BLE001
                text = f"(не удалось получить текст релиза: {e})"
            res["notes"].append({"version": r["ver"], "url": r["url"], "text": text})
    elif level == "patch":
        newer = sorted((r for r in rels if r["v"] > pad(cur) and line_key(r["v"], pim) == line_key(cur, pim)), key=lambda r: r["v"], reverse=True)
        for r in newer[:PATCH_CAP]:
            try:
                text = clean(r["notes"](cur), PATCH_NOTES_CAP)
            except Exception as e:  # noqa: BLE001
                text = f"(не удалось получить текст релиза: {e})"
            res["notes"].append({"version": r["ver"], "url": r["url"], "text": text})
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", required=True)
    ap.add_argument("--watchlist", required=True)
    ap.add_argument("--state", help="state.json: что уже сообщали")
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()

    env = parse_env(a.env)
    items = json.load(open(a.watchlist, encoding="utf-8"))["items"]
    reported = {}
    if a.state and os.path.exists(a.state) and os.path.getsize(a.state) > 2:
        try:
            reported = json.load(open(a.state, encoding="utf-8")).get("reported", {})
        except ValueError:
            reported = {}

    new, pending, errors, quiet = [], [], [], 0
    for it in items:
        try:
            r = check_item(it, env)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{it['name']}: {type(e).__name__}: {e}")
            continue
        if r["bump"]:
            (pending if reported.get(r["id"]) == r["latest"] else new).append(r)
        else:
            quiet += 1

    rank = {"major": 0, "minor": 1, "patch": 2}
    new.sort(key=lambda r: (rank[r["bump"]], r["name"]))
    pending.sort(key=lambda r: (rank[r["bump"]], r["name"]))
    os.makedirs(a.out_dir, exist_ok=True)
    json.dump({"new": [{"id": r["id"], "latest": r["latest"]} for r in new],
               "pending": [f"{r['name']} {r['current']} → {r['latest']} ({r['bump']})" for r in pending],
               "errors": errors, "checked": len(items), "quiet": quiet},
              open(os.path.join(a.out_dir, "result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    with open(os.path.join(a.out_dir, "digest.txt"), "w", encoding="utf-8") as f:
        f.write(f"Проверено компонентов: {len(items)}; актуальных версий: {quiet}; "
                f"новых релизов (major/minor/patch): {len(new)}; уже сообщали, но не обновлено: {len(pending)}; ошибок проверки: {len(errors)}\n")
        for r in new:
            f.write(f"\n=== {r['name']}: у нас {r['current']} → вышла {r['latest']} ({ {'major': 'МАЖОРНАЯ версия', 'minor': 'минорная версия', 'patch': 'ПАТЧ, исправления'}[r['bump']] })\n")
            f.write(f"Ссылка: {r['link']}\nНаши особенности: {r['hint']}\n")
            for n in r["notes"]:
                f.write(f"\n--- Текст релиза {n['version']} ({n['url']}):\n{n['text']}\n")
    print(f"новых: {len(new)}, ждут: {len(pending)}, тихих: {quiet}, ошибок: {len(errors)}", file=sys.stderr)


if __name__ == "__main__":
    main()
