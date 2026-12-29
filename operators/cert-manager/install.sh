#!/bin/bash
# cert-manager + ClusterIssuer'ы Let's Encrypt (staging и prod, HTTP-01 через Gateway public). Нужен Gateway: kube/gateway.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "cert-manager $CERT_MANAGER_VERSION"
helm_install cert-manager cert-manager cert-manager https://charts.jetstack.io "$CERT_MANAGER_VERSION" "$HERE/values.yaml"
step "ClusterIssuer'ы (ACME_EMAIL из cluster.env)"
kubectl apply "${KDRY[@]}" -f "$(render "$HERE/clusterissuers.yaml.tmpl")"
