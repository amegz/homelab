#!/bin/bash
# Cilium (kube-proxy replacement, WireGuard, dual-stack, Gateway API, Hubble) + пул LB IPAM из адресов ноды.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "Cilium $CILIUM_VERSION"
helm_install cilium cilium kube-system https://helm.cilium.io/ "$CILIUM_VERSION" "$HERE/values.yaml"
step "LB-пул (sharing-key) из cluster.env"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/lb-pool.yaml.tmpl")"
