#!/bin/bash
# Второй сегмент в netns t31: имитация git.example.com (Hetzner).
#  * DHCP выдаёт /32 (203.0.113.50) + шлюз 198.51.100.254 ВНЕ подсети (classless route 198.51.100.254/32 on-link, как у Hetzner);
#  * IPv6 статикой: 2001:db8:4a::1/64, шлюз fe80::1.
# Узлы видят друг друга через netns (он же шлюз для обоих): 203.0.113.10 <-> 203.0.113.50.
set -euo pipefail
NS=t31; D=/tank/VMs/test
ip link add br-t1 type bridge && ip link set br-t1 up
ip link add vt1-h type veth peer name vt1-n
ip link set vt1-h master br-t1 up
ip link set vt1-n netns $NS
ip tuntap add tap-t1 mode tap && ip link set tap-t1 master br-t1 up
ip -n $NS link set vt1-n up
ip -n $NS addr add 203.0.113.1/24 dev vt1-n     # чтобы dnsmasq выбрал интерфейс
ip -n $NS addr add 198.51.100.254/32 dev vt1-n      # «шлюз вне подсети»
ip -n $NS addr add 2001:db8:4a::ff/64 dev vt1-n
ip -n $NS addr add fe80::1/64 dev vt1-n         # v6-шлюз fe80::1
cat > $D/dnsmasq-t1.conf <<CONF
interface=vt1-n
bind-interfaces
port=0
no-resolv
no-hosts
dhcp-range=203.0.113.50,203.0.113.50,255.255.255.0,1h   # маска /24 только для выбора сегмента; клиенту отдаём /32 опцией ниже
dhcp-option=option:netmask,255.255.255.255
dhcp-option=option:router,198.51.100.254
dhcp-option=121,198.51.100.254/32,0.0.0.0,0.0.0.0/0,198.51.100.254
dhcp-option=option:dns-server,1.1.1.1,9.9.9.9
dhcp-leasefile=$D/t1.leases
pid-file=$D/dnsmasq-t1.pid
log-dhcp
log-facility=$D/dnsmasq-t1.log
CONF
ip netns exec $NS dnsmasq --conf-file=$D/dnsmasq-t1.conf
# доступ к Talos API ноды 2 с хоста NAS: 198.18.77.2:50002 -> 203.0.113.50:50000
ip netns exec $NS iptables -t nat -A PREROUTING -i up-n -p tcp --dport 50002 -j DNAT --to-destination 203.0.113.50:50000
ip netns exec $NS iptables -t nat -A POSTROUTING -o vt1-n -j MASQUERADE
echo "node2 segment up"
