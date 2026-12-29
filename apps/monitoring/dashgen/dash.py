"""Общая библиотека дашбордов и алертов Grafana (grafana-operator) для кластера homelab.

Зачем: один стиль для всех дашбордов (палитра, пороги, единицы, сетка) и меньше JSON руками.
Использование (образец — любой <компонент>/dashboards.py):

    import sys; sys.path.insert(0, "<корень репозитория>/apps/monitoring/dashgen")
    from dash import *
    d = Dash("Longhorn", "longhorn", tags=["storage"])
    d.row("Сводка")
    d.add(stat("Узлы", 'count(longhorn_node_status{condition="ready"}==1)', unit="none"), w=4, h=4)
    ...
    out = [d.manifest(namespace="longhorn-system", folder="f-storage")]
    out.append(rule_group_manifest(...))
    write_yaml("dashboards.yaml", out)

Запуск генератора: python3 -I <компонент>/dashboards.py  (пишет dashboards.yaml рядом). Манифест — в git, генератор тоже.
"""
import json
import sys

import yaml

DS = {"type": "prometheus", "uid": "victoriametrics"}

# Категориальная палитра (порядок фиксирован, по слотам; светлая колонка — читается и на тёмной теме Grafana)
CAT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
# Статусы (зарезервированы: только для состояния, не для «серии №4»)
GOOD, WARN, SERIOUS, CRIT = "#0ca30c", "#fab219", "#ec835a", "#d03b3b"
NEUTRAL = "#8b8a85"


def steps(*pairs, base=GOOD):
    """Пороги: steps((70, WARN), (90, CRIT)) -> зелёный до 70, жёлтый 70..90, красный от 90."""
    out = [{"color": base, "value": None}]
    out += [{"color": c, "value": v} for v, c in pairs]
    return {"mode": "absolute", "steps": out}


def inv_steps(*pairs, base=CRIT):
    """Пороги «чем больше, тем лучше»: inv_steps((10, WARN), (20, GOOD)) -> красный до 10, жёлтый 10..20, зелёный от 20."""
    return steps(*pairs, base=base)


def target(expr, legend="", ref="A", instant=False, fmt="time_series"):
    t = {"datasource": DS, "expr": expr, "legendFormat": legend, "refId": ref, "editorMode": "code"}
    if instant:
        t.update({"instant": True, "range": False})
    else:
        t.update({"range": True})
    if fmt != "time_series":
        t["format"] = fmt
    return t


def _targets(items):
    """items: строка | (expr, legend) | (expr, legend, {instant,...}) -> список target с refId A, B, ..."""
    if isinstance(items, str):
        items = [(items, "")]
    out = []
    for i, it in enumerate(items):
        if isinstance(it, str):
            it = (it, "")
        expr, legend = it[0], it[1]
        opts = it[2] if len(it) > 2 else {}
        out.append(target(expr, legend, ref=chr(65 + i), **opts))
    return out


def _panel(kind, title, targets, description, unit, decimals=None, thresholds=None, color=None, mappings=None,
           custom=None, overrides=None, options=None, minv=None, maxv=None):
    defaults = {"unit": unit, "mappings": mappings or [],
                "color": color or {"mode": "thresholds" if thresholds else "palette-classic"}}
    if thresholds:
        defaults["thresholds"] = thresholds
    if decimals is not None:
        defaults["decimals"] = decimals
    if minv is not None:
        defaults["min"] = minv
    if maxv is not None:
        defaults["max"] = maxv
    if custom:
        defaults["custom"] = custom
    return {"type": kind, "title": title, "description": description, "datasource": DS,
            "targets": _targets(targets), "fieldConfig": {"defaults": defaults, "overrides": overrides or []},
            "options": options or {}, "transparent": False}


def stat(title, expr, unit="short", description="", thresholds=None, decimals=None, graph=True, mappings=None,
         color_mode="value", instant=False, calc="lastNotNull", text_size=None, color=None):
    """Крупное число (+ спарклайн). thresholds=steps(...) красит значение; mappings=up_down_map() даёт UP/DOWN."""
    opts = {"reduceOptions": {"calcs": [calc], "fields": "", "values": False}, "colorMode": color_mode,
            "graphMode": "area" if graph else "none", "textMode": "auto", "justifyMode": "auto", "orientation": "auto",
            "wideLayout": True, "showPercentChange": False}
    if text_size:
        opts["text"] = {"valueSize": text_size}
    t = [(expr, "", {"instant": True})] if instant else [(expr, "")]
    return _panel("stat", title, t, description, unit, decimals, thresholds,
                  color or (None if thresholds else {"mode": "fixed", "fixedColor": CAT[0]}), mappings, options=opts)


def gauge(title, expr, unit="percent", description="", thresholds=None, minv=0, maxv=100, decimals=1):
    opts = {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "showThresholdLabels": False,
            "showThresholdMarkers": True, "orientation": "auto"}
    return _panel("gauge", title, [(expr, "", {"instant": True})], description, unit, decimals,
                  thresholds or steps((70, WARN), (90, CRIT)), None, None, None, opts, minv, maxv)


def timeseries(title, series, unit="short", description="", stack=False, fill=14, thresholds=None, minv=None,
               maxv=None, decimals=None, legend="list", calcs=None, line=2, colors=True, points=False,
               threshold_line=False, drawstyle="line"):
    """series: [(expr, legend)] ; legend: 'list' | 'table' | 'hidden'. colors=True — запросы красятся CAT по порядку
    (подходит, когда каждый запрос даёт одну серию); colors=False — палитра Grafana (много серий из одного запроса)."""
    custom = {"drawStyle": drawstyle, "lineWidth": line, "fillOpacity": fill, "gradientMode": "opacity",
              "showPoints": "auto" if points else "never", "spanNulls": 300000, "lineInterpolation": "linear",
              "stacking": {"mode": "normal" if stack else "none", "group": "A"}, "axisBorderShow": False,
              "axisPlacement": "auto", "barAlignment": 0, "pointSize": 5, "scaleDistribution": {"type": "linear"},
              "thresholdsStyle": {"mode": "dashed" if threshold_line else "off"}}
    tg = _targets(series)
    overrides = []
    if colors and len(tg) <= len(CAT):
        for i, t in enumerate(tg):
            overrides.append({"matcher": {"id": "byFrameRefID", "options": t["refId"]},
                              "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": CAT[i]}}]})
    opts = {"legend": {"showLegend": legend != "hidden", "displayMode": "table" if legend == "table" else "list",
                       "placement": "bottom", "calcs": calcs or (["lastNotNull", "max"] if legend == "table" else [])},
            "tooltip": {"mode": "multi", "sort": "desc"}}
    p = _panel("timeseries", title, series, description, unit, decimals, thresholds,
               {"mode": "thresholds"} if (thresholds and threshold_line and not colors) else {"mode": "palette-classic"},
               None, custom, overrides, opts, minv, maxv)
    if thresholds and threshold_line:
        p["fieldConfig"]["defaults"]["thresholds"] = thresholds
    return p


def bargauge(title, expr, unit="short", description="", legend="{{instance}}", thresholds=None, minv=0, maxv=None,
             mode="gradient", topk=None, decimals=None):
    """Горизонтальные полосы (топ-N, использование дисков/томов). Запрос — instant."""
    opts = {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "orientation": "horizontal",
            "displayMode": mode, "valueMode": "color", "namePlacement": "auto", "showUnfilled": True, "minVizHeight": 16,
            "minVizWidth": 8, "sizing": "auto", "legend": {"showLegend": False}}
    return _panel("bargauge", title, [(expr, legend, {"instant": True})], description, unit, decimals,
                  thresholds, None if thresholds else {"mode": "palette-classic"}, None, None, None, opts, minv, maxv)


def table(title, queries, description="", unit="short", hide=("Time", "__name__"), rename=None, overrides=None,
          sort_by=None, desc=True, decimals=None):
    """queries: [(expr, '')] -> instant, format table; несколько запросов склеиваются по меткам (join). rename: {'Value #A': 'CPU'}."""
    tg = []
    for i, q in enumerate(queries):
        expr = q[0] if not isinstance(q, str) else q
        tg.append(target(expr, "", ref=chr(65 + i), instant=True, fmt="table"))
    transforms = [{"id": "merge", "options": {}}] if len(tg) > 1 else []
    transforms.append({"id": "organize", "options": {"excludeByName": {h: True for h in hide}, "indexByName": {},
                                                      "renameByName": rename or {}}})
    p = _panel("table", title, [(t["expr"], "") for t in tg], description, unit, decimals, None, {"mode": "thresholds"}, None,
               {"align": "auto", "cellOptions": {"type": "auto"}, "inspect": False}, overrides,
               {"showHeader": True, "cellHeight": "sm", "footer": {"show": False},
                "sortBy": [{"displayName": sort_by, "desc": desc}] if sort_by else []})
    p["targets"] = tg
    p["transformations"] = transforms
    return p


def state_timeline(title, series, description="", mappings=None):
    """Полосы состояний во времени (UP/DOWN) — по одной на серию. Значения задаёт mappings (см. up_down_map)."""
    custom = {"fillOpacity": 85, "lineWidth": 0, "insertNulls": False, "spanNulls": False}
    opts = {"mergeValues": True, "showValue": "never", "alignValue": "center", "rowHeight": 0.85,
            "legend": {"showLegend": False, "displayMode": "list", "placement": "bottom"},
            "tooltip": {"mode": "single", "sort": "none"}}
    return _panel("state-timeline", title, series, description, "short", None, steps((1, GOOD), base=CRIT),
                  {"mode": "thresholds"}, mappings or up_down_map(), custom, None, opts)


def piechart(title, expr, unit="short", description="", legend="{{name}}"):
    opts = {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "pieType": "donut",
            "legend": {"showLegend": True, "displayMode": "table", "placement": "right", "values": ["value", "percent"]},
            "tooltip": {"mode": "single", "sort": "none"}, "displayLabels": []}
    return _panel("piechart", title, [(expr, legend, {"instant": True})], description, unit, None, None,
                  {"mode": "palette-classic"}, None, {"hideFrom": {"legend": False, "tooltip": False, "viz": False}}, None, opts)


def text(title, markdown):
    return {"type": "text", "title": title, "transparent": True,
            "options": {"mode": "markdown", "content": markdown}}


def up_down_map(up="UP", down="DOWN"):
    return [{"type": "value", "options": {"0": {"text": down, "color": CRIT, "index": 0},
                                          "1": {"text": up, "color": GOOD, "index": 1}}}]


def ok_problem_map(ok="OK", problem="ПРОБЛЕМА"):
    return [{"type": "value", "options": {"0": {"text": ok, "color": GOOD, "index": 0},
                                          "1": {"text": problem, "color": CRIT, "index": 1}}}]


def var_query(name, label, query, multi=True, all_=True, regex=""):
    """Переменная из label_values(...) VictoriaMetrics. В запросах использовать ТОЛЬКО =~"$name" (работает и с All, и с multi)."""
    v = {"name": name, "label": label, "type": "query", "datasource": DS, "query": {"query": query, "qryType": 1,
                                                                                       "refId": f"var-{name}"},
         "definition": query, "refresh": 2, "sort": 1, "multi": multi, "includeAll": all_, "regex": regex,
         "current": {"selected": True, "text": "All", "value": "$__all"} if all_ else {}}
    if all_:
        v["allValue"] = ".*"
    return v


class Dash:
    """Сборка дашборда. Сетка 24 колонки; add() кладёт панели слева направо, перенос по ширине; row() начинает новый ряд."""

    def __init__(self, title, uid, tags=(), refresh="1m", time_from="now-6h", variables=(), description=""):
        self.title, self.uid, self.tags, self.refresh = title, uid, list(tags), refresh
        self.time_from, self.variables, self.description = time_from, list(variables), description
        self.panels, self._id, self._x, self._y, self._rowh = [], 0, 0, 0, 0

    def row(self, title):
        self._newline()
        self._id += 1
        self.panels.append({"type": "row", "title": title, "collapsed": False, "id": self._id,
                            "gridPos": {"h": 1, "w": 24, "x": 0, "y": self._y}, "panels": []})
        self._y += 1

    def _newline(self):
        if self._x:
            self._y += self._rowh
            self._x, self._rowh = 0, 0

    def add(self, panel, w=6, h=6):
        if self._x + w > 24:
            self._newline()
        self._id += 1
        panel["id"] = self._id
        panel["gridPos"] = {"h": h, "w": w, "x": self._x, "y": self._y}
        self.panels.append(panel)
        self._x += w
        self._rowh = max(self._rowh, h)
        if self._x >= 24:
            self._newline()

    def json(self):
        self._newline()
        return {"uid": self.uid, "title": self.title, "description": self.description, "tags": self.tags,
                "timezone": "browser", "schemaVersion": 39, "version": 1, "editable": True, "graphTooltip": 1,
                "refresh": self.refresh, "time": {"from": self.time_from, "to": "now"},
                "timepicker": {"refresh_intervals": ["30s", "1m", "5m", "15m", "1h"]},
                "templating": {"list": self.variables}, "annotations": {"list": []}, "links": [],
                "panels": self.panels}

    def manifest(self, namespace, folder, name=None):
        """GrafanaDashboard (grafana-operator); folder — uid из apps/monitoring/folders.yaml."""
        return {"apiVersion": "grafana.integreatly.org/v1beta1", "kind": "GrafanaDashboard",
                "metadata": {"name": name or self.uid, "namespace": namespace},
                "spec": {"allowCrossNamespaceImport": True, "instanceSelector": {"matchLabels": {"dashboards": "grafana"}},
                         "folderUID": folder, "resyncPeriod": "30m",
                         "json": json.dumps(self.json(), ensure_ascii=False, indent=1)}}


# ---------------------------------------------------------------- алерты
def alert(uid, title, cond, for_="5m", severity="warning", summary="", description="", no_data="OK",
          err="KeepLast", window=600):
    """Правило алерта. cond — PromQL, который возвращает серии ТОЛЬКО когда плохо (например `up{job="x"} == 0` или
    `node_filesystem_avail_bytes / node_filesystem_size_bytes < 0.1`). Для отсутствия метрики: `absent(up{job="x"})`.
    severity: critical | warning. summary/description — шаблоны Grafana: {{ $labels.instance }}, {{ $values.A }} не нужен.
    no_data: OK (по умолчанию: нет серий = всё хорошо) | Alerting | NoData | KeepLast."""
    assert severity in ("critical", "warning"), "severity: critical|warning"
    assert len(uid) <= 40, "uid правила <= 40 символов"
    expr = f"({cond}) * 0 + 1"      # 1 на каждую серию-нарушителя (метки сохраняются)
    q = {"datasource": DS, "expr": expr, "instant": True, "range": False, "refId": "A", "editorMode": "code",
         "intervalMs": 1000, "maxDataPoints": 43200}
    red = {"datasource": {"type": "__expr__", "uid": "__expr__"}, "type": "reduce", "expression": "A", "reducer": "last",
           "refId": "B", "settings": {"mode": "dropNN"}}
    thr = {"datasource": {"type": "__expr__", "uid": "__expr__"}, "type": "threshold", "expression": "B", "refId": "C",
           "conditions": [{"evaluator": {"type": "gt", "params": [0]}}]}
    return {"uid": uid, "title": title, "condition": "C", "for": for_, "noDataState": no_data, "execErrState": err,
            "labels": {"severity": severity},
            "annotations": {"summary": summary or title, "description": description},
            "data": [{"refId": "A", "datasourceUid": "victoriametrics", "relativeTimeRange": {"from": window, "to": 0},
                      "model": q},
                     {"refId": "B", "datasourceUid": "__expr__", "model": red},
                     {"refId": "C", "datasourceUid": "__expr__", "model": thr}],
            "_cond": cond}


def rule_group_manifest(name, namespace, folder, rules, interval="1m", group=None):
    """GrafanaAlertRuleGroup. Имя группы = name (уникально в папке). Доставка — корневая политика (Telegram)."""
    clean = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rules]
    return {"apiVersion": "grafana.integreatly.org/v1beta1", "kind": "GrafanaAlertRuleGroup",
            "metadata": {"name": name, "namespace": namespace},
            "spec": {"allowCrossNamespaceImport": True, "instanceSelector": {"matchLabels": {"dashboards": "grafana"}},
                     "folderUID": folder, "interval": interval, "name": group or name, "rules": clean,
                     "resyncPeriod": "30m"}}


class _Dumper(yaml.SafeDumper):
    pass


def _str(dumper, data):
    if "\n" in data:
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


_Dumper.add_representer(str, _str)


def write_yaml(path, docs, header=""):
    with open(path, "w", encoding="utf-8") as f:
        if header:
            f.write("".join(f"# {ln}\n" for ln in header.strip().splitlines()))
        for i, d in enumerate(docs):
            if i:
                f.write("---\n")
            f.write(yaml.dump(d, Dumper=_Dumper, allow_unicode=True, sort_keys=False, width=10000))
    print(f"{path}: {len(docs)} документов", file=sys.stderr)
