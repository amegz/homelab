#!/bin/bash
# Gateway public (80 -> https, 443 для m.example.com) + сертификаты m-example-com (m.example.com) и mail-example-com (mail.example.com). Нужны Cilium и cert-manager (ClusterIssuer'ы).
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "Gateway public и сертификат m.example.com"
kubectl apply "${KDRY[@]}" -f "$HERE/gateway.yaml"
kwait certificate/m-example-com gateway Ready 300s
kwait certificate/mail-example-com gateway Ready 300s
kwait certificate/registry-example-com gateway Ready 300s
kwait certificate/plex-example-com gateway Ready 300s
kwait certificate/vms-example-com gateway Ready 300s
kwait certificate/home-example-com gateway Ready 300s
kwait certificate/mailadmin-example-com gateway Ready 300s
kwait certificate/longhorn-example-com gateway Ready 300s
kwait certificate/hubble-example-com gateway Ready 300s
