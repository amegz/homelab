#!/bin/bash
# Лаба на NAS: изолированная сеть, повторяющая L3 прода (203.0.113.10/31, gw 203.0.113.11).
# Шлюз .147 живёт ТОЛЬКО в netns t31, таблицу маршрутов NAS это не затрагивает.
#
#   ВМ -- tap-t0 -- br-t0 -- vt-h ~~ vt-n [netns t31: 203.0.113.11/31] -- up-n ~~ up-h [host 198.18.77.1/30] -- NAT -- br0
set -euo pipefail
NS=t31
ip netns add $NS
ip link add br-t0 type bridge && ip link set br-t0 up
ip link add vt-h type veth peer name vt-n
ip link set vt-h master br-t0 up
ip link set vt-n netns $NS
ip -n $NS link set lo up
ip -n $NS addr add 203.0.113.11/31 dev vt-n && ip -n $NS link set vt-n up
ip -n $NS addr add 2001:db8:2:1::1/64 dev vt-n   # v6-шлюз прода (::1); /64 вся on-link
ip netns exec $NS sysctl -qw net.ipv6.conf.all.forwarding=1
ip tuntap add tap-t0 mode tap
ip link set tap-t0 master br-t0 up
# uplink netns <-> host
ip link add up-h type veth peer name up-n
ip link set up-n netns $NS
ip addr add 198.18.77.1/30 dev up-h && ip link set up-h up
ip -n $NS addr add 198.18.77.2/30 dev up-n && ip -n $NS link set up-n up
ip -n $NS route add default via 198.18.77.1
ip netns exec $NS sysctl -qw net.ipv4.ip_forward=1
ip netns exec $NS iptables -t nat -A POSTROUTING -o up-n -j MASQUERADE
iptables -t nat -A POSTROUTING -s 198.18.77.0/30 ! -o up-h -j MASQUERADE -m comment --comment homelab-lab
echo "netns up"
