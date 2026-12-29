#!/bin/bash
# Реальный NAS: мост br0 (+ sysctl bridge-nf-call=0 + Cilium devices=br0) в режиме try 240 с; подтверждаем (auto) ТОЛЬКО если все проверки прошли;
# иначе ждём самооткат Talos и чистим Cilium (CiliumNodeConfig + рестарт агента). Лог: stdout.
cd "$(dirname "$0")/../../.."
export TALOSCONFIG=$PWD/talos/_out-prod/talosconfig KUBECONFIG=$PWD/talos/_out-prod/kubeconfig
TN="talosctl -n 192.0.2.10 -e 192.0.2.10"; PATCH=@talos/worker/nas/20-bridge-patch.yaml
log() { echo "[$(date +%T)] $*"; }
cilpod() { kubectl -n kube-system get pod -l k8s-app=cilium -o wide --no-headers | awk '/ nas /{print $1}'; }
restart_cilium() { kubectl -n kube-system delete pod $(cilpod) --wait=false >/dev/null; sleep 5
  until kubectl -n kube-system get pod -l k8s-app=cilium -o wide --no-headers | awk '/ nas /{exit !($2=="1/1")}'; do sleep 2; done; }
http() { curl -s -m4 -o /dev/null -w '%{http_code}' "$@"; }
check() {  # $1 = интерфейс с адресами
  local ok=1 IF=$1 A; A=$(timeout 8 $TN get addresses 2>&1)
  for x in "$IF/192.0.2.10/24" "$IF/2001:db8:1:1::5/64" "$IF/fe80::1/64"; do echo "$A" | grep -q "$x" || { log "  ✗ нет $x"; ok=0; }; done
  timeout 8 talosctl -n 2001:db8:1:1::5 -e 2001:db8:2:1::2 get hostname >/dev/null 2>&1 || { log "  ✗ m -> nas по v6"; ok=0; }
  local good=0; for i in $(seq 15); do   # hostPort после рестарта агента прогревается 5–25 с: нужны 4 успеха подряд
    if [ "$(http http://192.0.2.10:24400/identity)" = 200 ] && [ "$(http -6 'http://[2001:db8:1:1::5]:24400/identity')" = 200 ]; then good=$((good+1)); else good=0; fi
    [ $good -ge 4 ] && break; sleep 2; done
  [ $good -ge 4 ] || { log "  ✗ Plex hostPort (v4/v6) нестабилен"; ok=0; }
  [ "$(http -6 https://plex.example.com/identity)" = 200 ] || { log "  ✗ Plex gateway v6"; ok=0; }
  [ "$(http --resolve plex.example.com:443:203.0.113.20 https://plex.example.com/identity)" = 200 ] || { log "  ✗ Plex через n3"; ok=0; }
  [ "$(kubectl get nodes --no-headers | grep -c ' Ready')" = 3 ] || { log "  ✗ не все ноды Ready"; ok=0; }
  [ "$(kubectl -n vms get vmi --no-headers 2>/dev/null | grep -c Running)" = "$(kubectl -n vms get vmi --no-headers 2>/dev/null | wc -l)" ] || { log "  ✗ ВМки не Running"; ok=0; }
  [ -z "$(kubectl get pods -A --no-headers | grep -v -E 'Running|Completed')" ] || { log "  ✗ есть не-Running поды"; ok=0; }
  return $((1-ok))
}
log "== до"; check enp4s0 || { log "до применения уже не ок — стоп"; exit 1; }
log "== применяем мост (try 240 c)"
$TN patch mc --patch $PATCH --mode=try --timeout 240s | tail -1
kubectl apply -f kube/cilium/nas-devices.yaml >/dev/null; restart_cilium; log "агент Cilium перезапущен с devices=br0"
log "== проверки под мостом"
if check br0; then
  log "== всё ок — подтверждаем (auto)"; $TN patch mc --patch $PATCH --mode=auto | tail -1
  sleep 20; log "== после подтверждения"; check br0 && log "ГОТОВО: мост br0 на NAS постоянный" || log "после подтверждения проверки не прошли — разбираться вручную!"
else
  log "== проверки не прошли — не подтверждаем, ждём самооткат"
  until ! $TN get addresses 2>/dev/null | grep -q "br0/192.0.2.10"; do sleep 4; done
  log "мост откатился"; kubectl -n kube-system delete ciliumnodeconfig nas-devices >/dev/null; restart_cilium; sleep 25
  log "после очистки: plex-lan=$(http http://192.0.2.10:24400/identity)"
fi
log КОНЕЦ
