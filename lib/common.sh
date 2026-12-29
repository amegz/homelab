#!/bin/bash
# Общие функции установщиков. В начале скрипта компонента:   . "$(dirname "$0")/../../lib/common.sh"
# Окружение:  LAB=1 (по умолчанию) — лаба, LAB=0 — прод (kubeconfig talos/_out-prod/kubeconfig);
#             DRY=1 — только проверка на сервере (--dry-run=server), ничего не меняется (имеет смысл на уже установленном кластере).
# Все адреса и версии — в cluster.env (в корне репозитория).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
set -a; . "$ROOT/cluster.env"; set +a
LAB="${LAB:-1}"; DRY="${DRY:-0}"
if [ "$LAB" = 1 ]; then OUT_NAME="${OUT:-_out}"; else OUT_NAME="${OUT:-_out-prod}"; fi
OUTDIR="$ROOT/talos/$OUT_NAME"                       # kubeconfig/talosconfig и rendered/ (в git не идёт)
export KUBECONFIG="${KUBECONFIG:-$OUTDIR/kubeconfig}"
ENV_VARS="$(grep -oE '^[A-Z0-9_]+=' "$ROOT/cluster.env" | tr -d '=' | sed 's/^/$/' | tr '\n' ' ')"
KDRY=(); [ "$DRY" = 1 ] && KDRY=(--dry-run=server)   # для kubectl apply
t0=$(date +%s)
step() { echo "[$(( $(date +%s)-t0 ))s] $*"; }

# render <шаблон.tmpl> -> подставляет переменные cluster.env, печатает путь к результату в $OUTDIR/rendered/
render() {
  local out="$OUTDIR/rendered/$(basename "${1%.tmpl}")"
  mkdir -p "$OUTDIR/rendered"
  envsubst "$ENV_VARS" < "$1" > "$out"
  if grep -n '\${' "$out" >&2; then echo "нерасшифрованные переменные в $out" >&2; return 1; fi
  echo "$out"
}

# helm_install <имя> <чарт> <namespace> <repo-url> <версия> <values.yaml> [доп. аргументы helm]
helm_install() {
  local name=$1 chart=$2 ns=$3 repo=$4 ver=$5 values=$6; shift 6
  local mode=(--wait --timeout 10m); [ "$DRY" = 1 ] && mode=(--dry-run=server)
  helm upgrade --install "$name" "$chart" --namespace "$ns" --create-namespace --repo "$repo" --version "$ver" -f "$values" "${mode[@]}" "$@" >/dev/null
}

# ensure_ns <namespace> [метка=значение ...]  — namespace с метками (например pod-security.kubernetes.io/enforce=privileged)
ensure_ns() {
  local ns=$1; shift
  kubectl create ns "$ns" --dry-run=client -o yaml | kubectl apply "${KDRY[@]}" -f - >/dev/null
  [ "$DRY" = 1 ] || for l in "$@"; do kubectl label ns "$ns" "$l" --overwrite >/dev/null; done
}

# kwait <ресурс> <namespace> <condition> [timeout] — в режиме DRY пропускается
kwait() { [ "$DRY" = 1 ] || kubectl -n "$2" wait --for="condition=$3" "$1" --timeout="${4:-300s}"; }
