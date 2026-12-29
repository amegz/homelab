#!/bin/bash
# Выполняется ВНУТРИ ubuntu-test (talosctl и dnsmasq-DHCP на enp2s0 там: без адреса maintenance-API Talos не стартует). Этап A: talos-br0 -> статика на порту net0 (аналог enp4s0).
set -euo pipefail
cd ~; rm -rf lab; mkdir lab; cd lab
talosctl gen config brlab https://198.51.100.50:6443 --install-disk /dev/vda --output-types controlplane,talosconfig -o . >/dev/null
cat >> controlplane.yaml <<'YAML'
---
apiVersion: v1alpha1
kind: LinkAliasConfig
name: net0
selector:
  match: glob("02:00:00:00:00:09", mac(link.permanent_addr))
---
apiVersion: v1alpha1
kind: LinkConfig
name: net0
addresses:
  - address: 198.51.100.50/24
  - address: fd00:20::50/64
YAML
talosctl validate -c controlplane.yaml -m metal
talosctl apply-config --insecure -n 198.51.100.50 -e 198.51.100.50 -f controlplane.yaml
echo "применено, ждём..."; sleep 40
talosctl --talosconfig talosconfig -n 198.51.100.50 -e 198.51.100.50 get addresses | grep -E "net0|enp"
