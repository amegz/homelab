#!/bin/bash
# Установка control plane на ноду, загруженную в maintenance-режим Talos (образ factory.talos.dev со схемой SCHEMATIC_ID):
# конфиг -> apply-config -> bootstrap etcd -> kubeconfig. apply-config СТИРАЕТ диск из UnattendedInstallConfig.
# Запуск:  ./install.sh talos   (или talos/install.sh). API=<адрес ноды в maintenance-режиме>, по умолчанию NODE_V4 из cluster.env.
# PHASE=prepare : секреты, конфиг, показ дисков и сети ноды -> стоп, на ноде ничего не меняется.
# PHASE=install : apply-config, bootstrap, kubeconfig по уже собранному конфигу.
# PHASE=all (по умолчанию) — обе фазы подряд.
# Секреты — talos/secrets.yaml: создаются, если файла нет, и не перегенерируются. Вывод — talos/_out (в git не идёт).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/.."; cd "$HERE"
. "$ROOT/lib/common.sh"      # cluster.env, render(), step()
API="${API:-$NODE_V4}"
PHASE="${PHASE:-all}"
CFG="$OUTDIR/controlplane-node.yaml"
export TALOSCONFIG="$OUTDIR/talosconfig"

if [ "$PHASE" != install ]; then
step "1/5 секреты и конфиг"
[ -f secrets.yaml ] || talosctl gen secrets -o secrets.yaml >/dev/null
render config/20-node.yaml.tmpl >/dev/null
talosctl gen config --with-secrets secrets.yaml homelab "https://$KUBE_FQDN:6443" --kubernetes-version "$K8S_VERSION" \
  --with-docs=false --with-examples=false --output-types controlplane,talosconfig --output "$OUTDIR" --force >/dev/null
talosctl machineconfig patch "$OUTDIR/controlplane.yaml" --patch @config/00-reset.yaml --patch @config/10-cluster.yaml \
  --patch @"$OUTDIR/rendered/20-node.yaml" --patch @config/30-storage.yaml --output "$CFG"
talosctl validate --config "$CFG" --mode metal

step "2/5 maintenance API на $API: диски и сеть ноды"
until talosctl get disks -n "$API" -e "$API" --insecure >/dev/null 2>&1; do sleep 2; done
talosctl get disks -n "$API" -e "$API" --insecure
talosctl get links -n "$API" -e "$API" --insecure
talosctl get addresses -n "$API" -e "$API" --insecure
fi
if [ "$PHASE" = prepare ]; then
  step "стоп перед apply-config (сотрёт диск). Продолжить:  PHASE=install $0"; exit 0
fi

step "3/5 apply-config (API maintenance-режима открыт без аутентификации)"
talosctl apply-config --insecure -n "$API" -e "$API" --file "$CFG"
talosctl config endpoint "$API" >/dev/null; talosctl config node "$API" >/dev/null
step "   установка на диск; ждём аутентифицированный API"
sleep 20; until talosctl version >/dev/null 2>&1; do sleep 3; done

step "4/5 bootstrap etcd"
until talosctl bootstrap 2>/dev/null; do sleep 3; done

step "5/5 kubeconfig"
talosctl kubeconfig "$OUTDIR/kubeconfig" --force
export KUBECONFIG="$OUTDIR/kubeconfig"
until kubectl get nodes 2>/dev/null | grep -q .; do sleep 3; done
step "готово"; kubectl get nodes -o wide
