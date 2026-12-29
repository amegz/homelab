#!/bin/bash
D=/tank/VMs/test; NS=t31
[ -f $D/dnsmasq-t1.pid ] && kill $(cat $D/dnsmasq-t1.pid) 2>/dev/null
ip netns exec $NS iptables -t nat -D PREROUTING -i up-n -p tcp --dport 50002 -j DNAT --to-destination 203.0.113.50:50000 2>/dev/null
ip netns exec $NS iptables -t nat -D POSTROUTING -o vt1-n -j MASQUERADE 2>/dev/null
ip link del tap-t1 2>/dev/null; ip link del br-t1 2>/dev/null; ip link del vt1-h 2>/dev/null
echo "node2 segment down"
