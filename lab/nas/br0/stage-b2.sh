#!/bin/bash
# ВНУТРИ ubuntu-test. B2: применить мост насовсем (auto), сверить MAC/адреса/link-local, перезагрузить и сверить снова.
cd ~/lab
T="talosctl --talosconfig talosconfig -n 198.51.100.50 -e 198.51.100.50"
show() { $T get addresses 2>&1 | awk 'NR>1{print $5,$NF}' | grep -v -E "lo|cilium"; $T get links 2>&1 | awk '$4 ~ /^(br0|enp1s0)$/ {print $4,$9,$10}'; $T get routestatus 2>&1 | grep -E "br0|enp1s0" | awk '{print $4,$5,$6,$7}' | head -6; }
echo "== применяем насовсем"; $T apply-config -f bridge.yaml --mode=auto 2>&1 | tail -2; sleep 15; show
echo "== перезагрузка"; $T reboot 2>&1 | tail -1; sleep 75
for i in $(seq 20); do $T version >/dev/null 2>&1 && break; sleep 5; done
echo "== после перезагрузки"; show
echo "== пинг с этого хоста по v4, v6 и link-local:"
ping -c1 -W2 198.51.100.50 | grep -E "bytes from"; ping6 -c1 -W2 -I enp2s0 fe80::ff:fe00:50 | grep -E "bytes from"
