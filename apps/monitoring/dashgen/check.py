#!/usr/bin/env python3
"""Проверка дашбордов и правил алертов против живой VictoriaMetrics: каждый запрос должен исполняться без ошибок и (лучше) возвращать данные.

Использование:
  kubectl -n monitoring port-forward svc/vmsingle-vm <ЛОКАЛЬНЫЙ_ПОРТ>:8429 &      # у каждого агента свой порт!
  python3 -I check.py --vm http://localhost:<ЛОКАЛЬНЫЙ_ПОРТ> файл1.yaml [файл2.yaml ...]

Что делает: достаёт expr из панелей (targets) и правил (data[].model.expr), подставляет макросы Grafana ($__rate_interval и т.п.),
переменные дашборда ($job, ${node}) заменяет на `.*`, выполняет instant-запрос.
Итог по каждому запросу: OK (есть данные) / ПУСТО (синтаксис верен, данных нет — допустимо для редких событий, но объясни) / ОШИБКА (чинить).
Для алертов пустой результат — норма (условие «плохо» не выполняется); смотрим, что `cond` корректен, и отдельно показываем число серий
самого условия без «* 0 + 1».
Дополнительно проверяет: уникальность uid, пересечения gridPos, наличие unit у stat/timeseries/gauge/bargauge, severity и summary у правил.
Код выхода 1, если есть ОШИБКА или нарушение правил.
"""
import argparse
import json
import re
import sys
import urllib.parse
import urllib.request

import yaml

MACROS = {"$__rate_interval": "5m", "${__rate_interval}": "5m", "$__interval": "1m", "${__interval}": "1m",
          "$__range": "1h", "${__range}": "1h", "$__interval_ms": "60000", "$__range_s": "3600"}


def expand(expr, var_names):
    for k, v in MACROS.items():
        expr = expr.replace(k, v)
    for n in var_names:
        expr = expr.replace("${" + n + "}", ".*").replace("$" + n, ".*")
    return expr


def query(vm, expr):
    url = vm.rstrip("/") + "/api/v1/query?" + urllib.parse.urlencode({"query": expr})
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            d = json.load(r)
        return d["status"], d.get("data", {}).get("result", []), ""
    except urllib.error.HTTPError as e:
        return "error", [], e.read().decode("utf-8", "ignore")[:300]
    except Exception as e:  # noqa: BLE001
        return "error", [], str(e)[:300]


def walk_panels(panels):
    for p in panels:
        yield p
        if p.get("type") == "row" and p.get("panels"):
            yield from walk_panels(p["panels"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vm", required=True)
    ap.add_argument("files", nargs="+")
    a = ap.parse_args()
    bad, uids = 0, {}
    for path in a.files:
        for doc in yaml.safe_load_all(open(path, encoding="utf-8")):
            if not doc:
                continue
            kind = doc.get("kind")
            name = doc["metadata"]["name"]
            if kind == "GrafanaDashboard":
                dj = json.loads(doc["spec"]["json"])
                print(f"\n=== Дашборд {dj['title']} ({dj['uid']}) [{path}]")
                if dj["uid"] in uids:
                    print(f"  НАРУШЕНИЕ: uid {dj['uid']} уже есть в {uids[dj['uid']]}"); bad += 1
                uids[dj["uid"]] = path
                if not doc["spec"].get("folderUID"):
                    print("  НАРУШЕНИЕ: нет folderUID"); bad += 1
                vars_ = [v["name"] for v in dj.get("templating", {}).get("list", [])]
                boxes = []
                for p in walk_panels(dj["panels"]):
                    g = p["gridPos"]
                    boxes.append((g["x"], g["y"], g["w"], g["h"], p.get("title")))
                    if p["type"] in ("stat", "timeseries", "gauge", "bargauge", "table") and not p.get("fieldConfig", {}).get("defaults", {}).get("unit"):
                        print(f"  НАРУШЕНИЕ: нет unit у панели «{p.get('title')}»"); bad += 1
                    for t in p.get("targets", []):
                        expr = expand(t["expr"], vars_)
                        st, res, err = query(a.vm, expr)
                        tag = "ОШИБКА" if st != "success" else ("OK" if res else "ПУСТО")
                        if tag == "ОШИБКА":
                            bad += 1
                        if tag != "OK":
                            print(f"  [{tag}] «{p.get('title')}»: {t['expr'][:140]}" + (f"\n        {err}" if err else ""))
                for i, b1 in enumerate(boxes):
                    for b2 in boxes[i + 1:]:
                        if b1[0] < b2[0] + b2[2] and b2[0] < b1[0] + b1[2] and b1[1] < b2[1] + b2[3] and b2[1] < b1[1] + b1[3]:
                            print(f"  НАРУШЕНИЕ: панели пересекаются: «{b1[4]}» и «{b2[4]}»"); bad += 1
                n = len(list(walk_panels(dj["panels"])))
                print(f"  панелей: {n}")
            elif kind == "GrafanaAlertRuleGroup":
                print(f"\n=== Группа алертов {name} [{path}]")
                if not doc["spec"].get("folderUID"):
                    print("  НАРУШЕНИЕ: нет folderUID"); bad += 1
                for r in doc["spec"]["rules"]:
                    if r["uid"] in uids:
                        print(f"  НАРУШЕНИЕ: uid правила {r['uid']} повторяется"); bad += 1
                    uids[r["uid"]] = path
                    if r["labels"].get("severity") not in ("critical", "warning"):
                        print(f"  НАРУШЕНИЕ: {r['uid']}: severity"); bad += 1
                    if not r["annotations"].get("summary"):
                        print(f"  НАРУШЕНИЕ: {r['uid']}: нет summary"); bad += 1
                    expr = r["data"][0]["model"]["expr"]
                    st, res, err = query(a.vm, expand(expr, []))
                    inner = expr[1:expr.rindex(") * 0 + 1")] if expr.startswith("(") and expr.endswith(") * 0 + 1") else expr
                    st2, res2, err2 = query(a.vm, expand(inner, []))
                    if st != "success" or st2 != "success":
                        print(f"  [ОШИБКА] {r['uid']}: {err or err2}"); bad += 1
                    else:
                        state = f"СРАБАТЫВАЕТ СЕЙЧАС ({len(res2)} сер.)" if res2 else "не срабатывает"
                        print(f"  [{r['labels']['severity']:8}] {r['uid']:38} {state}")
    print("\nИТОГ:", "есть замечания" if bad else "замечаний нет", f"({bad})")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
