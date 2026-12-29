#!/bin/bash
# Выполнить скрипт на домашней ноде Talos через привилегированный под, вывод забрать через talosctl read.
# Нужен, пока apiserver не достаёт до kubelet:10250 (LAN-адрес ноды): kubectl exec/logs не работают, а под и talosctl — да.
#   lab/nas/host-run.sh [-d] '<sh-скрипт>'
# Внутри пода (Alpine, privileged, hostPID, hostNetwork):  /host = корень ноды (zfs/zpool: chroot /host /usr/local/sbin/zfs ...; в хосте НЕТ shell),
# /out = /var/tmp/hostrun на ноде.  С -d дополнительно: /data = /var/mnt/tank (hostPath, read-only, rslave).
# Переменные: NODE (nas-lab), V6 (адрес ноды для talosctl), IMG.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export KUBECONFIG="$ROOT/talos/_out-prod/kubeconfig" TALOSCONFIG="$ROOT/talos/_out-prod/talosconfig"
NODE="${NODE:-nas-lab}"; V6="${V6:-2001:db8:1:1::10}"; IMG="${IMG:-docker.io/library/alpine:3.20}"
DATA=0; [ "${1:-}" = -d ] && { DATA=1; shift; }
SCRIPT="${1:?скрипт}"
SCRIPT_IND=$(printf '%s\n' "$SCRIPT" | sed 's/^/            /')   # отступ под YAML-блок
NAME="hostrun-$(date +%H%M%S)-$RANDOM"; NS=kube-system
DATAVOL=""; DATAMNT=""
if [ "$DATA" = 1 ]; then
  DATAVOL='    - {name: data, hostPath: {path: /var/mnt/tank}}'
  DATAMNT="        - {name: data, mountPath: /data, readOnly: ${DATA_RO:-true}, mountPropagation: HostToContainer}"
fi
kubectl apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Pod
metadata: {name: $NAME, namespace: $NS, labels: {app: hostrun}}
spec:
  nodeName: $NODE
  hostPID: true
  hostNetwork: ${HOSTNET:-true}
  restartPolicy: Never
  tolerations: [{operator: Exists}]
  containers:
    - name: c
      image: $IMG
      securityContext: {privileged: true}
      command: [sh, -c]
      args:
        - |
          {
$SCRIPT_IND
          } > /out/$NAME.out 2>&1; echo \$? > /out/$NAME.rc
      volumeMounts:
        - {name: host, mountPath: /host}
        - {name: out, mountPath: /out}
$DATAMNT
  volumes:
    - {name: host, hostPath: {path: /}}
    - {name: out, hostPath: {path: /var/tmp/hostrun, type: DirectoryOrCreate}}
$DATAVOL
EOF
for _ in $(seq 1 90); do
  ph=$(kubectl -n $NS get pod $NAME -o jsonpath='{.status.phase}' 2>/dev/null || true)
  [ "$ph" = Succeeded ] || [ "$ph" = Failed ] && break; sleep 2
done
[ "${ph:-}" = Succeeded ] || [ "${ph:-}" = Failed ] || { echo "под $NAME не завершился (фаза: ${ph:-?}); kubectl -n $NS describe pod $NAME" >&2; exit 1; }
talosctl read -n "$V6" -e "$V6" "/var/tmp/hostrun/$NAME.out"
rc=$(talosctl read -n "$V6" -e "$V6" "/var/tmp/hostrun/$NAME.rc" 2>/dev/null | tr -d '[:space:]' || true)
kubectl -n $NS delete pod $NAME --wait=false >/dev/null 2>&1 || true
[ "${rc:-1}" = 0 ] || { echo "[скрипт завершился с кодом ${rc:-?}]" >&2; exit 1; }
