#!/bin/bash
# Диагностика «hostPort под br0 даёт RST»: мост try 200 c + CiliumNodeConfig devices=br0 + рестарт агента, замеры, pcap, авто-очистка.
# Вывод: $OUT/log.txt, $OUT/br0.pcap, $OUT/cilium-*.txt
cd "$(dirname "$0")/../../.."
OUT=${1:?каталог вывода}; mkdir -p $OUT
export TALOSCONFIG=$PWD/talos/_out-prod/talosconfig KUBECONFIG=$PWD/talos/_out-prod/kubeconfig
TN="talosctl -n 192.0.2.10 -e 192.0.2.10"
cilpod() { kubectl -n kube-system get pod -l k8s-app=cilium -o wide --no-headers | awk '/ nas /{print $1}'; }
cil() { timeout 40 kubectl -n kube-system exec $(cilpod) -c cilium-agent -- "$@" 2>&1; }
log() { echo "[$(date +%T)] $*"; }
exec > $OUT/log.txt 2>&1
ct() { $TN read /proc/net/stat/nf_conntrack | awk 'NR>1{inv+=strtonum("0x"$5); drp+=strtonum("0x"$12); ed+=strtonum("0x"$13)} END{print "invalid="inv" drop="drp" early_drop="ed}'; }
log "conntrack до: $(ct)"
log "применяем мост + sysctl bridge-nf=0, try 200s"
$TN patch mc --patch @talos/worker/nas/20-bridge-patch.yaml --patch @lab/nas/br0/21-bridge-nf-off.yaml --mode=try --timeout 200s | tail -1
log "bridge-nf-call-iptables=$($TN read /proc/sys/net/bridge/bridge-nf-call-iptables)"
sleep 2
kubectl apply -f lab/nas/br0/cilium-nas-devices.yaml >/dev/null
log "рестарт агента"; kubectl -n kube-system delete pod $(cilpod) --wait=false >/dev/null
sleep 5; until kubectl -n kube-system get pod -l k8s-app=cilium -o wide --no-headers | awk '/ nas /{exit !($2=="1/1")}'; do sleep 2; done
log "агент Ready"; sleep 5
log "conntrack перед замерами: $(ct)"
ok=0; for i in $(seq 12); do c=$(curl -s -m3 -o /dev/null -w '%{http_code}' http://192.0.2.10:24400/identity); [ "$c" = 200 ] && ok=$((ok+1)); log "v4=$c"; sleep 1; done
log "ИТОГ v4: $ok/12 успешных"
log "conntrack после: $(ct)"
for i in 1 2 3; do log "v6=$(curl -6 -s -m3 -o /dev/null -w '%{http_code}' 'http://[2001:db8:1:1::5]:24400/identity')"; done
log "ждём конца окна try и чистим"
until ! $TN get addresses 2>/dev/null | grep -q "br0/192.0.2.10"; do sleep 4; done
log "мост откатился"
kubectl -n kube-system delete ciliumnodeconfig nas-devices >/dev/null
kubectl -n kube-system delete pod $(cilpod) --wait=false >/dev/null; sleep 5
until kubectl -n kube-system get pod -l k8s-app=cilium -o wide --no-headers | awk '/ nas /{exit !($2=="1/1")}'; do sleep 2; done
sleep 12; log "после очистки: plex-lan=$(curl -s -m5 -o /dev/null -w '%{http_code}' http://192.0.2.10:24400/identity)"
log "КОНЕЦ"
