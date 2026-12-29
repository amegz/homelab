#!/bin/bash
# Лаба: (пере)создать воркер (нода 2, UEFI, сеть как у Hetzner) и присоединить к кластеру.
# Требует работающий control plane (talos/install.sh) и netns-node2.sh на NAS. Диск ноды 2 пересоздаётся.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/.."; cd "$ROOT/talos"
set -a; . "$ROOT/cluster.env"; . ./worker/worker-lab.env; set +a
export TALOSCONFIG="$PWD/_out/talosconfig" KUBECONFIG="$PWD/_out/kubeconfig"
t0=$(date +%s); step(){ echo "[$(( $(date +%s)-t0 ))s] $*"; }
W="-n 127.0.0.1:50002 -e 127.0.0.1:50002"

step "1/5 конфиг воркера (endpoint https://$KUBE_FQDN:6443)"
mkdir -p _out/rendered
envsubst '$SCHEMATIC_ID $TALOS_VERSION $W_FQDN $W_MAC $W_V6 $W_GW_V6 $W_LOCATION' < worker/10-worker.yaml.tmpl > _out/rendered/10-worker.yaml
talosctl gen config --with-secrets secrets.yaml homelab "https://$KUBE_FQDN:6443" --kubernetes-version "$K8S_VERSION" \
  --with-docs=false --with-examples=false --output-types worker --output _out/worker.yaml --force >/dev/null
talosctl machineconfig patch _out/worker.yaml --patch @worker/00-reset.yaml --patch @_out/rendered/10-worker.yaml --patch @worker/20-storage.yaml --output _out/w-lab.yaml
talosctl validate --config _out/w-lab.yaml --mode metal

step "2/5 чистая ВМка 2 на NAS (install-режим: kernel/initramfs Talos напрямую)"
kubectl delete node "${W_FQDN%%.*}" --ignore-not-found --wait=false >/dev/null   # иначе старая запись ноды сойдёт за "готово"
ssh -o BatchMode=yes nas.example.com 'D=/tank/VMs/test; [ -f $D/qemu2.pid ] && sudo kill $(sudo cat $D/qemu2.pid) 2>/dev/null; sleep 2
  sudo rm -f $D/node2.qcow2 $D/node2-vars.fd $D/serial2.log $D/t1.leases; sudo $D/vm2-start.sh install' 2>&1 | grep -vE "X11|setlocale" || true
(ss -tln | grep -q ":50002 ") || ssh -fN -o ExitOnForwardFailure=yes -o BatchMode=yes -L 50002:198.18.77.2:50002 nas.example.com

step "3/5 ждём DHCP и maintenance API"
until talosctl get disks $W --insecure >/dev/null 2>&1; do sleep 3; done
talosctl get addresses $W --insecure 2>/dev/null | grep -E "enp|eth" | grep -v fe80 | awk '{print "   адрес:",$6}'
talosctl get routes $W --insecure 2>/dev/null | grep -E "inet4" | grep -vE "local|/128" | awk '{print "   маршрут:",$6,$7}'

step "4/5 apply-config (установка на диск, UEFI)"
until talosctl apply-config --insecure $W --file _out/w-lab.yaml 2>/dev/null; do sleep 2; done

step "5/5 ждём ноду в кластере"
until kubectl get nodes --no-headers 2>/dev/null | grep -q "^${W_FQDN%%.*} .* Ready"; do sleep 5; done
step "готово"; kubectl get nodes -o wide
