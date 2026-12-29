#!/bin/bash
# Снос лабы (идемпотентно).
NS=t31
iptables -t nat -D POSTROUTING -s 198.18.77.0/30 ! -o up-h -j MASQUERADE -m comment --comment homelab-lab 2>/dev/null
ip link del tap-t0 2>/dev/null
ip link del br-t0 2>/dev/null
ip link del up-h 2>/dev/null
ip netns del $NS 2>/dev/null
echo "netns down"
