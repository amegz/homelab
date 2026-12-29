#!/bin/bash
# Набор типов ВМок для панели/kubectl: только те, что запускаются на nas (instancetypes.yaml). Идемпотентно.
#  1) KubeVirt CR с выключенным автодеплоем common-instancetypes (иначе virt-operator вернёт удалённое);
#  2) применить instancetypes.yaml (15 типов u1/o1);  3) удалить остальные VirtualMachineClusterInstancetype поставщика kubevirt.io.
# ВМки не страдают: у них типы зафиксированы в ControllerRevision на момент создания.
HERE="$(cd "$(dirname "$0")" && pwd)"; . "$HERE/../../lib/common.sh"
step "KubeVirt CR (автодеплой типов выключен)"
kubectl apply "${KDRY[@]}" -f "$HERE/kubevirt-cr.yaml" >/dev/null
step "типы ВМок из instancetypes.yaml"
kubectl apply "${KDRY[@]}" -f "$HERE/instancetypes.yaml" >/dev/null
step "предпочтения ОС из preferences.yaml (автодеплой virt-operator выключен — иначе пропали бы)"
kubectl apply "${KDRY[@]}" -f "$HERE/preferences.yaml" >/dev/null
KEEP=$(grep -E '^  name: ' "$HERE/instancetypes.yaml" | awk '{print $2}')
step "удаляем лишние типы поставщика kubevirt.io"
n=0
for t in $(kubectl get virtualmachineclusterinstancetype -l instancetype.kubevirt.io/vendor=kubevirt.io -o name); do
  name=${t##*/}
  echo "$KEEP" | grep -qx "$name" && continue
  [ "$DRY" = 1 ] && { n=$((n+1)); continue; }
  kubectl delete "$t" --ignore-not-found >/dev/null && n=$((n+1))
done
step "готово: оставлено $(echo "$KEEP" | wc -l), удалено $n; сейчас в кластере: $(kubectl get virtualmachineclusterinstancetype --no-headers 2>/dev/null | wc -l)"
