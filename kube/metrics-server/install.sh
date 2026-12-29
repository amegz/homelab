#!/bin/bash
# metrics-server (kubectl top). kubelet-insecure-tls: см. values.yaml.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "metrics-server $METRICS_SERVER_VERSION"
helm_install metrics-server metrics-server kube-system https://kubernetes-sigs.github.io/metrics-server/ "$METRICS_SERVER_VERSION" "$HERE/values.yaml"
