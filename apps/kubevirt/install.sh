#!/bin/bash
# ВМки на домашнем NAS: KubeVirt + CDI + локальные диски (NVMe). Нужны: нода nas Ready (role=home, taint home), /dev/kvm.
# Всё сидит ТОЛЬКО на ноде nas. Сеть ВМок: режим pod (NAT через Cilium). Мост br-iso/br0 и Multus — следующие шаги.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
KV="https://github.com/kubevirt/kubevirt/releases/download/$KUBEVIRT_VERSION"
CDI="https://github.com/kubevirt/containerized-data-importer/releases/download/$CDI_VERSION"
HOME_PLACE='{"spec":{"template":{"spec":{"affinity":null,"nodeSelector":{"role":"home"},"tolerations":[{"key":"home","operator":"Exists"}]}}}}'

step "локальное хранилище (StorageClass nas-local -> /var/lib/vm-disks на NVMe ноды nas)"
ensure_ns local-path-storage pod-security.kubernetes.io/enforce=privileged    # helper-под монтирует hostPath
kubectl apply "${KDRY[@]}" -f "$HERE/local-path.yaml" >/dev/null

step "KubeVirt $KUBEVIRT_VERSION: operator (1 реплика, на ноде nas вместо control-plane)"
# с 1.10 CRD kubevirts больше 256 КиБ и не влезает в аннотацию client-side apply — только server-side
kubectl apply --server-side --force-conflicts "${KDRY[@]}" -f "$KV/kubevirt-operator.yaml" >/dev/null
if [ "$DRY" != 1 ]; then
  kubectl -n kubevirt patch deploy virt-operator -p "$HOME_PLACE" >/dev/null
  kubectl -n kubevirt scale deploy virt-operator --replicas=1 >/dev/null
  kubectl -n kubevirt rollout status deploy/virt-operator --timeout=300s
fi
kubectl apply "${KDRY[@]}" -f "$HERE/kubevirt-cr.yaml" >/dev/null
step "KubeVirt: ждём Available (скачивание образов на nas, до ~10 минут)"
kwait kubevirt/kubevirt kubevirt Available 900s

step "типы ВМок (только запускаемые на nas)"
bash "$HERE/instancetypes.sh"
step "CDI $CDI_VERSION"
kubectl apply "${KDRY[@]}" -f "$CDI/cdi-operator.yaml" >/dev/null
[ "$DRY" = 1 ] || kubectl -n cdi patch deploy cdi-operator -p "$HOME_PLACE" >/dev/null
kubectl apply "${KDRY[@]}" -f "$HERE/cdi-cr.yaml" >/dev/null
[ "$DRY" = 1 ] || kubectl wait cdi/cdi --for=condition=Available --timeout=600s
step "CDI: профиль хранилища nas-local (RWO, Filesystem — local-path сам этого не сообщает)"
if [ "$DRY" != 1 ]; then
  for i in $(seq 30); do kubectl get storageprofile nas-local >/dev/null 2>&1 && break; sleep 2; done
  kubectl patch storageprofile nas-local --type=merge -p '{"spec":{"claimPropertySets":[{"accessModes":["ReadWriteOnce"],"volumeMode":"Filesystem"}]}}' >/dev/null
fi
step "размещение ВМок: toleration home для launcher-подов в vms (MutatingAdmissionPolicy)"
kubectl apply "${KDRY[@]}" -f "$HERE/vm-placement.yaml" >/dev/null
step "namespace vms и сети для ВМок (isolated: br-iso без uplink; lan: br0) — нужны Multus (multus.yaml) и мост br0 на ноде"
kubectl apply "${KDRY[@]}" -f "$HERE/ns-vms.yaml" -f "$HERE/nad-isolated.yaml" -f "$HERE/nad-lan.yaml" >/dev/null 2>&1 || echo "   (сети: нужен Multus — см. README)"
kubectl apply "${KDRY[@]}" -f "$HERE/servicemonitor.yaml" >/dev/null   # метрики для VictoriaMetrics (нужны CRD из operators/prometheus-crds)
step "готово: kubectl -n kubevirt get pods -o wide ; тестовая ВМка — apps/kubevirt/vm-test.yaml"
