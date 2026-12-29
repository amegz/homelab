#!/bin/bash
# Метрики Stalwart для мониторинга: включает экспорт Prometheus (/metrics/prometheus на HTTP-слушателе, без авторизации — порт только внутри кластера) и PodMonitor.
# Идемпотентно, Stalwart не перезапускается. Нужны: работающий Stalwart, Secret stalwart-admin (recovery-admin, как у stalwart-configure.py), CRD из operators/prometheus-crds.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "включаю экспорт Prometheus в Stalwart (JMAP, через port-forward)"
kubectl -n mail port-forward svc/stalwart 18081:8080 >/dev/null 2>&1 & PF=$!; trap 'kill $PF 2>/dev/null' EXIT
for _ in $(seq 1 20); do sleep 1; curl -s -o /dev/null -m 2 http://127.0.0.1:18081/ && break; done
STALWART_CRED=$(kubectl -n mail get secret stalwart-admin -o jsonpath='{.data.recovery-admin}' | base64 -d) python3 -I - <<'PY'
import base64, json, os, sys, urllib.request
URL = "http://127.0.0.1:18081/jmap"
USING = ["urn:ietf:params:jmap:core", "urn:stalwart:jmap"]
def call(calls):
    req = urllib.request.Request(URL, json.dumps({"using": USING, "methodCalls": calls}).encode(), {
        "content-type": "application/json", "authorization": "Basic " + base64.b64encode(os.environ["STALWART_CRED"].encode()).decode()})
    out = json.load(urllib.request.urlopen(req, timeout=60))["methodResponses"]
    for name, body, _ in out:
        if name == "error" or body.get("notUpdated"):
            sys.exit("ОШИБКА %s: %s" % (name, json.dumps(body, ensure_ascii=False)))
    return out
lst = call([["x:Metrics/get", {"ids": ["singleton"]}, "g"]])[0][1]["list"]
cur = lst[0] if lst else {"id": "singleton"}      # синглтон: id всегда singleton (как в stalwart-configure.py)
if (cur.get("prometheus") or {}).get("@type") == "Enabled":
    print("Prometheus уже включён")
else:
    call([["x:Metrics/set", {"update": {cur["id"]: {"prometheus": {"@type": "Enabled"}}}}, "s"]])
    print("Prometheus включён: /metrics/prometheus")
# настройки Stalwart применяет только после ReloadSettings (без него эндпоинт отвечает 404); без перезапуска
call([["x:Action/set", {"create": {"a": {"@type": "ReloadSettings"}}}, "r"]])
print("ReloadSettings выполнен")
PY
step "PodMonitor"
kubectl apply "${KDRY[@]}" -f "$HERE/podmonitor.yaml" >/dev/null
