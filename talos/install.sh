#!/bin/bash
# Установка Talos на ВМку с Ubuntu: kexec -> apply-config -> bootstrap -> kubeconfig.
# Лаба (по умолчанию):  ./install.sh talos
# Прод:                  SSH="ssh m.example.com" API=m.example.com LAB=0 CONSOLE="console=ttyS0 console=tty0" ./install.sh talos   (или talos/install.sh)
# Адреса и версии берутся из cluster.env (корень репозитория), в конфигах остаются DNS-имена.
# Секреты: лаба (LAB=1) каждый раз генерирует НОВЫЕ (talos/secrets.yaml, старый -> .prev, в git не идёт).
#          Прод (LAB=0) использует talos/secrets-prod.yaml: если файла нет — создаёт, если есть — НЕ перегенерирует (идёт в git, приватная репа).
# Вывод: лаба -> talos/_out, прод -> talos/_out-prod (раздельно, чтобы не перепутать kubeconfig/talosconfig).
# PHASE=prepare  : секреты, конфиг, kexec, проверка maintenance-режима -> СТОП перед необратимым apply-config (диск не тронут,
#                  откат = перезагрузка ВМки). PHASE=install : apply-config, bootstrap, kubeconfig по готовому каталогу вывода.
# PHASE=all (по умолчанию) — всё подряд (лаба).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$HERE/.."; cd "$HERE"
SSH="${SSH:-$ROOT/lab/ssh-lab.sh}"; API="${API:-127.0.0.1}"; LAB="${LAB:-1}"
# лаба и прод разведены: свои секреты и каталог вывода (прод-секреты talos/secrets-prod.yaml идут в git, лабораторные — нет)
if [ "$LAB" = 1 ]; then OUT="${OUT:-_out}"; SECRETS="${SECRETS:-secrets.yaml}"; else OUT="${OUT:-_out-prod}"; SECRETS="${SECRETS:-secrets-prod.yaml}"; fi
export OUT
. "$ROOT/lib/common.sh"      # cluster.env, render(), step()
CONSOLE="${CONSOLE:-console=tty0 console=ttyS0}"      # лаба: логи в serial.log
IP_ARGS="ip=${NODE_V4}::${GW_V4}:${NODE_V4_NETMASK}:${NODE_FQDN}:eth0:off"
export TALOSCONFIG="$PWD/$OUT/talosconfig"
PHASE="${PHASE:-all}"
t0=$(date +%s); step(){ echo "[$(( $(date +%s)-t0 ))s] $*"; }

if [ "$PHASE" != install ]; then
step "1/7 секреты и конфиг"
if [ -f "$SECRETS" ]; then
  if [ "$LAB" = 1 ]; then mv "$SECRETS" "$SECRETS.prev"; talosctl gen secrets -o "$SECRETS" >/dev/null
  else echo "   $SECRETS уже есть — используем существующие секреты (не перегенерируем)"; fi
else talosctl gen secrets -o "$SECRETS" >/dev/null; fi
render config/20-node.yaml.tmpl >/dev/null
talosctl gen config --with-secrets "$SECRETS" homelab "https://$KUBE_FQDN:6443" --kubernetes-version "$K8S_VERSION" \
  --with-docs=false --with-examples=false --output-types controlplane,talosconfig --output "$OUT" --force >/dev/null
talosctl machineconfig patch "$OUT/controlplane.yaml" --patch @config/00-reset.yaml --patch @config/10-cluster.yaml \
  --patch @"$OUT/rendered/20-node.yaml" --patch @config/30-storage.yaml --output "$OUT/m-example-com.yaml"
talosctl validate --config "$OUT/m-example-com.yaml" --mode metal

if [ "$LAB" = 1 ]; then
  step "2/7 туннель к API через NAS (lab)"
  ssh -fN -o ExitOnForwardFailure=yes -o BatchMode=yes -L 50000:198.18.77.2:50000 -L 16443:198.18.77.2:6443 -L 50002:198.18.77.2:50002 nas.example.com
fi

step "3/7 kexec на целевой ВМке"
$SSH "sudo env SCHEMATIC_ID=$SCHEMATIC_ID TALOS_VERSION=$TALOS_VERSION CONSOLE='$CONSOLE' IP_ARGS='$IP_ARGS' bash -s" < "$HERE/kexec.sh"

step "   ждём maintenance API и показываем, что увидит установщик (ничего не применено)"
until talosctl get disks -n "$API" -e "$API" --insecure >/dev/null 2>&1; do sleep 2; done
talosctl get disks -n "$API" -e "$API" --insecure 2>/dev/null | grep -vE "loop|sr0"
talosctl get links -n "$API" -e "$API" --insecure 2>/dev/null | grep -E " ether " | grep -vE "bond|dummy" | awk '{print "   link:",$4,"mac="$9,$11}'
talosctl get addresses -n "$API" -e "$API" --insecure 2>/dev/null | grep AddressStatus | grep -vE "fe80| lo" | awk '{print "   адрес:",$4}'
talosctl get routes -n "$API" -e "$API" --insecure 2>/dev/null | grep RouteStatus | grep -vE "fe80|local/|/128|ff00" | awk '{print "   маршрут:",$4,"->",$6,$7}'
fi
if [ "$PHASE" = prepare ]; then
  step "СТОП перед необратимым шагом. Следующее — apply-config: стирает диск. Откат сейчас: перезагрузка ВМки (диск не тронут)."
  echo "Продолжить:  PHASE=install <те же переменные> $0"; exit 0
fi

step "4/7 ждём maintenance API и применяем конфиг сразу (API открыт без аутентификации!)"
until talosctl apply-config --insecure -n "$API" -e "$API" --file "$OUT/m-example-com.yaml" 2>/dev/null; do sleep 2; done
step "   конфиг применён, идёт установка на диск"

step "5/7 ждём аутентифицированный API после установки"
talosctl config endpoint "$API" >/dev/null; talosctl config node "$API" >/dev/null
sleep 20; until talosctl version >/dev/null 2>&1; do sleep 3; done

step "6/7 bootstrap etcd"
until talosctl bootstrap 2>/dev/null; do sleep 3; done

step "7/7 kubeconfig"
talosctl kubeconfig "$OUT/kubeconfig" --force
if [ "$LAB" = 1 ]; then
  sed -i "s#server: https://$KUBE_FQDN:6443#server: https://127.0.0.1:16443\n    tls-server-name: $KUBE_FQDN#" $OUT/kubeconfig
fi
export KUBECONFIG="$PWD/$OUT/kubeconfig"
until kubectl get nodes 2>/dev/null | grep -q .; do sleep 3; done
step "готово"; kubectl get nodes -o wide
