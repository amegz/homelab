#!/bin/bash
# Изоляция лабы nas-lab от ПРОД-кластера: tap-nlab не может обращаться к нодам m и n2 (любой порт, v4+v6).
# ВМка в br0 ходит к роутеру по L2, мимо маршрутизации NAS, поэтому правила — в bridge-семействе nft (hook forward).
# Нужна на время фаз 3-5 (Talos ставится с воркер-конфигом прода и иначе сразу попытался бы вступить в кластер).
#   isolate.sh on|head|off|status     (на NAS, sudo).
#   on   = закрыто всё к m и n2;  head = к m (control plane) можно, n2 закрыт;  off = без ограничений.
#   Воркер Talos получает сертификат apid у trustd на control plane (50001): при `on` его API не поднимается вообще (выяснено в лабе),
#   поэтому реально рабочий режим лабы — `head` (но с ним нода вступает в прод-кластер).
set -euo pipefail
TAP=tap-nlab; T=nlab_isolate
M4=203.0.113.10;  M6=2001:db8:2:1::2          # m.example.com / kube.example.com
N4=203.0.113.216;   N6=2001:db8:4:1::1        # n2.example.com
case "${1:-status}" in
on)
  nft delete table bridge $T 2>/dev/null || true
  nft add table bridge $T
  nft add chain bridge $T forward '{ type filter hook forward priority -200; policy accept; }'
  nft add rule bridge $T forward iifname "$TAP" ip daddr "{ $M4, $N4 }" counter drop
  nft add rule bridge $T forward iifname "$TAP" ip6 daddr "{ $M6, $N6 }" counter drop
  echo "изоляция включена"; nft list table bridge $T;;
head)
  nft delete table bridge $T 2>/dev/null || true
  nft add table bridge $T
  nft add chain bridge $T forward '{ type filter hook forward priority -200; policy accept; }'
  nft add rule bridge $T forward iifname "$TAP" ip daddr $N4 counter drop
  nft add rule bridge $T forward iifname "$TAP" ip6 daddr $N6 counter drop
  echo "к m (голове) можно, n2 закрыт"; nft list table bridge $T;;
off) nft delete table bridge $T 2>/dev/null && echo "изоляция снята" || echo "и не была включена";;
status) nft list table bridge $T 2>/dev/null || echo "изоляции нет";;
*) echo "on|head|off|status"; exit 2;;
esac
