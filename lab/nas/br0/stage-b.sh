#!/bin/bash
# ВНУТРИ ubuntu-test. Этап B: перенос адресов с порта net0 на мост br0 (MAC моста = MAC порта) через `--mode=try`.
# B1: `try` без подтверждения -> убеждаемся, что конфиг применился и ЧЕРЕЗ минуту откатился. B2: подтверждение (auto).
set -uo pipefail
cd ~/lab
T="talosctl --talosconfig talosconfig -n 198.51.100.50 -e 198.51.100.50"
MAC=02:00:00:00:00:09
BASE=$(sed '/^kind: LinkConfig/,$d' controlplane.yaml | sed '$d')     # всё до документа LinkConfig (включая LinkAliasConfig)
# BASE заканчивается на '---' удалённым; формируем новый файл: исходный минус LinkConfig + мост
awk '/^---$/{n++} {print}' controlplane.yaml >/dev/null
python3 - "$MAC" <<'PY'
import sys,re
mac=sys.argv[1]
s=open('controlplane.yaml').read()
docs=s.split('\n---\n')
docs=[d for d in docs if not re.search(r'^kind: LinkConfig\s*$',d,re.M)]
docs.append(f"""apiVersion: v1alpha1
kind: BridgeConfig
name: br0
links:
  - net0
hardwareAddr: {mac}
stp:
  enabled: false
addresses:
  - address: 198.51.100.50/24
  - address: fd00:20::50/64
""")
open('bridge.yaml','w').write('\n---\n'.join(docs))
PY
talosctl validate -c bridge.yaml -m metal || exit 1
echo "== до:"; $T get addresses | awk 'NR>1{print $5,$NF}' | grep -v -E "lo|cilium"
echo "== B1: try (60 c), без подтверждения"
$T apply-config -f bridge.yaml --mode=try --timeout 60s 2>&1 | tail -3
sleep 8
echo "== сразу после применения:"; $T get addresses 2>&1 | awk 'NR>1{print $5,$NF}' | grep -v -E "lo|cilium"
echo "== жду откат (70 c)"; sleep 75
echo "== после отката:"; $T get addresses 2>&1 | awk 'NR>1{print $5,$NF}' | grep -v -E "lo|cilium"
