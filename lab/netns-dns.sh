#!/bin/bash
# ТОЛЬКО ЛАБА, пока записи kube.example.com не созданы на DNS-провайдере: DNS-override внутри netns t31.
# Любой DNS-запрос с ВМок (на 9.9.9.9/1.1.1.1/DHCP-DNS) перенаправляется на локальный dnsmasq,
# который отвечает за kube.example.com адресами ноды, остальное форвардит на 1.1.1.1.
#   netns-dns.sh up|down     (адреса из cluster.env (бывший node.env), путь передать: NODE_ENV=/tank/VMs/test/node.env)
set -euo pipefail
NS=t31; D=/tank/VMs/test; . "${NODE_ENV:-$D/node.env}"
case "${1:-up}" in
up)
  cat > $D/dnsmasq-dns.conf <<CONF
port=5353
bind-dynamic
no-resolv
no-hosts
server=1.1.1.1
address=/${KUBE_FQDN}/${NODE_V4}
address=/${KUBE_FQDN}/${NODE_V6}
pid-file=$D/dnsmasq-dns.pid
log-facility=$D/dnsmasq-dns.log
CONF
  ip netns exec $NS dnsmasq --conf-file=$D/dnsmasq-dns.conf
  for i in vt-n vt1-n; do for p in udp tcp; do
    ip netns exec $NS iptables -t nat -A PREROUTING -i $i -p $p --dport 53 -j REDIRECT --to-ports 5353
  done; done
  echo "lab dns override up: ${KUBE_FQDN} -> ${NODE_V4}, ${NODE_V6}";;
down)
  for i in vt-n vt1-n; do for p in udp tcp; do
    ip netns exec $NS iptables -t nat -D PREROUTING -i $i -p $p --dport 53 -j REDIRECT --to-ports 5353 2>/dev/null || true
  done; done
  [ -f $D/dnsmasq-dns.pid ] && kill "$(cat $D/dnsmasq-dns.pid)" 2>/dev/null || true
  echo "lab dns override down";;
esac
