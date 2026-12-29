#!/bin/bash
# Сетевой тест подов «каждый с каждым» между m, n3 и nas-lab (v4 и v6 адреса подов) + скачивание 20 МБ (ловит чёрные дыры MTU).
#   lab/nas/nettest.sh up|run|down|all      all = up + run   (поды nt-m, nt-n3, nt-nas в kube-system, httpd на :8080)
# Клиенты на m и n3 — kubectl exec; клиент на nas-lab — через host-run.sh (exec до домашней ноды может не работать).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; export KUBECONFIG="$ROOT/talos/_out-prod/kubeconfig"
NODES="m n3 nas-lab"; short(){ [ "$1" = nas-lab ] && echo nas || echo "$1"; }
IMG=docker.io/library/busybox:1.36   # в нём есть httpd; в alpine он в отдельном пакете

up() {
  for n in $NODES; do s=$(short $n)
    kubectl -n kube-system delete pod nt-$s --ignore-not-found --wait=true >/dev/null 2>&1
    kubectl -n kube-system apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Pod
metadata: {name: nt-$s, namespace: kube-system, labels: {app: nettest-pod}}
spec:
  nodeName: $n
  restartPolicy: Never
  tolerations: [{operator: Exists}]
  containers:
    - name: c
      image: $IMG
      command: [sh, -c]
      args: ["mkdir -p /www; dd if=/dev/urandom of=/www/big.bin bs=1M count=20 status=none; echo ok-$s > /www/index.html; exec httpd -f -p [::]:8080 -h /www"]
EOF
  done
  kubectl -n kube-system wait --for=condition=Ready pod -l app=nettest-pod --timeout=180s >/dev/null || { echo "не все поды Ready"; kubectl -n kube-system get pods -l app=nettest-pod -o wide; return 1; }
  kubectl -n kube-system get pods -l app=nettest-pod -o custom-columns=ПОД:.metadata.name,НОДА:.spec.nodeName,IPS:.status.podIPs --no-headers
}

ips() {   # "v4 v6" по семейству адреса (порядок в podIPs зависит от основного семейства ноды: у nas-lab с nodeIP v6-первым он «v6, v4»)
  local a; a=$(kubectl -n kube-system get pod nt-$1 -o jsonpath='{range .status.podIPs[*]}{.ip}{"\n"}{end}')
  echo "$(echo "$a" | grep -v : | head -1) $(echo "$a" | grep : | head -1)"
}

# Скрипт клиента: для каждого сервера — малый GET по v4 и v6 и скачивание big.bin по v4 (секунды/ошибка)
client_script() {  # $1 = клиентская нода (короткое имя)
  local c=$1 s v4 v6
  for srv in m n3 nas; do [ "$srv" = "$c" ] && continue
    read -r v4 v6 <<<"$(ips $srv)"
    cat <<EOF
t4=\$(wget -q -T6 -O- http://$v4:8080/index.html 2>&1 | head -1); t6=\$(wget -q -T6 -O- "http://[$v6]:8080/index.html" 2>&1 | head -1)
s=\$(date +%s); wget -q -T20 -O /dev/null http://$v4:8080/big.bin 2>/dev/null; rc=\$?; d=\$(( \$(date +%s)-s ))
printf '%-4s -> %-4s  v4: %-10s v6: %-10s  20МБ/v4: %s\n' $c $srv "\${t4:-FAIL}" "\${t6:-FAIL}" "\$( [ \$rc = 0 ] && echo "\${d}s" || echo "FAIL(rc=\$rc, \${d}s)")"
EOF
  done
}

run() {
  echo "=== матрица (ok-<нода> = запрос дошёл до пода на той ноде)"
  for c in m n3; do kubectl -n kube-system exec nt-$c -- sh -c "$(client_script $c)" 2>&1; done
  HOSTNET=false "$ROOT/lab/nas/host-run.sh" "$(client_script nas)" 2>&1
}
down() { kubectl -n kube-system delete pod -l app=nettest-pod --wait=false >/dev/null 2>&1; echo "поды теста удалены"; }

case "${1:-all}" in up) up;; run) run;; down) down;; all) up && run;; *) echo "up|run|down|all"; exit 2;; esac
