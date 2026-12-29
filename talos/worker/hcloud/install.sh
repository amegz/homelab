#!/bin/bash
# Нода Hetzner Cloud -> Talos worker -> в кластер.  Сервер уже создан (hetzner/ terraform) и загружен в rescue-режим.
# Запуск:  talos/worker/hcloud/install.sh <IP> <fqdn> [location] [role]     напр.:  ./install.sh 203.0.113.216 n2.example.com nbg1 git
# PHASE=prepare  : только конфиг (секреты прод, patch, validate), сервер не трогается.
# PHASE=install  : запись образа hcloud на диск в rescue, reboot, apply-config, ожидание ноды Ready.
# Диск сервера в rescue перезаписывается целиком — запускать только для нового пустого сервера.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/../../.."; cd "$ROOT/talos"
IP="${1:?IP сервера}"; W_FQDN="${2:?fqdn ноды}"; W_LOCATION="${3:-nbg1}"; W_ROLE="${4:-git}"
NODE="${W_FQDN%%.*}"; PHASE="${PHASE:-all}"
export LAB=0 OUT=_out-prod; . "$ROOT/lib/common.sh"
export W_FQDN W_LOCATION W_ROLE
export TALOSCONFIG="$PWD/$OUT_NAME/talosconfig"
mkdir -p "$OUT_NAME/rendered"

step "1/5 конфиг воркера $W_FQDN (endpoint https://$KUBE_FQDN:6443, секреты secrets-prod.yaml)"
envsubst '$SCHEMATIC_ID $TALOS_VERSION $W_FQDN $W_LOCATION $W_ROLE' < "$HERE/10-hcloud.yaml.tmpl" > "$OUT_NAME/rendered/10-hcloud-$NODE.yaml"
talosctl gen config --with-secrets secrets-prod.yaml homelab "https://$KUBE_FQDN:6443" --kubernetes-version "$K8S_VERSION" \
  --with-docs=false --with-examples=false --output-types worker --output "$OUT_NAME/worker.yaml" --force >/dev/null
PATCHES=(--patch @"$HERE/../00-reset.yaml" --patch @"$OUT_NAME/rendered/10-hcloud-$NODE.yaml")
if [ -n "${W_V4:-}" ] && [ -n "${W_V6:-}" ]; then   # IPv6 первым в адресах ноды: W_V4=<ipv4> W_V6=<ipv6> ./install.sh ...
  export W_V4 W_V6; envsubst '$W_V4 $W_V6' < "$HERE/20-nodeip.yaml.tmpl" > "$OUT_NAME/rendered/20-nodeip-$NODE.yaml"
  PATCHES+=(--patch @"$OUT_NAME/rendered/20-nodeip-$NODE.yaml")
fi
talosctl machineconfig patch "$OUT_NAME/worker.yaml" "${PATCHES[@]}" --patch @config/30-storage.yaml --output "$OUT_NAME/$NODE.yaml"
talosctl validate --config "$OUT_NAME/$NODE.yaml" --mode cloud
[ "$PHASE" = prepare ] && { echo "конфиг: talos/$OUT_NAME/$NODE.yaml"; exit 0; }

step "2/5 образ Talos hcloud-amd64 ($TALOS_VERSION, schematic из cluster.env) -> /dev/sda в rescue"
ssh -o BatchMode=yes root@"$IP" "set -e; curl -fsSL https://factory.talos.dev/image/$SCHEMATIC_ID/$TALOS_VERSION/hcloud-amd64.raw.xz | xz -d | dd of=/dev/sda bs=4M conv=fsync status=none; sync; echo записано; (sleep 1; reboot) >/dev/null 2>&1 &"

step "3/5 ждём maintenance API Talos на $IP:50000 (открыт без аутентификации до apply-config!)"
sleep 20
until talosctl get disks -n "$IP" -e "$IP" --insecure >/dev/null 2>&1; do sleep 3; done
talosctl get disks -n "$IP" -e "$IP" --insecure 2>/dev/null | grep -vE "loop|sr0"

step "4/5 apply-config"
until talosctl apply-config --insecure -n "$IP" -e "$IP" --file "$OUT_NAME/$NODE.yaml" 2>/dev/null; do sleep 2; done

step "5/5 ждём ноду $NODE в кластере"
until kubectl get node "$NODE" >/dev/null 2>&1; do sleep 5; done
kubectl wait --for=condition=Ready node/"$NODE" --timeout=600s
step "готово"; kubectl get nodes -o wide
