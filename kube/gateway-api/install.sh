#!/bin/bash
# Gateway API CRD (standard-канал) — нужны Cilium Gateway и cert-manager. Версия: GATEWAY_API_VERSION.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "Gateway API CRD $GATEWAY_API_VERSION"
for c in gatewayclasses gateways httproutes referencegrants grpcroutes backendtlspolicies tlsroutes; do
  kubectl apply --server-side "${KDRY[@]}" -f "https://raw.githubusercontent.com/kubernetes-sigs/gateway-api/$GATEWAY_API_VERSION/config/crd/standard/gateway.networking.k8s.io_$c.yaml" >/dev/null
done
