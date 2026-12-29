#!/bin/bash
# Сборка и публикация образа недельного отчёта в реестр GitLab (CLUSTER_REPORT_IMAGE из cluster.env).
#   apps/cluster-report/build.sh           собрать локально и проверить `claude --version`
#   PUSH=1 apps/cluster-report/build.sh    ещё и отправить в реестр (нужен `docker login registry.example.com` — токен с правом write_registry)
# Тег образа задаёт cluster.env: CLAUDE_CODE_VERSION-<номер сборки>. Поменял Dockerfile — увеличь номер сборки в CLUSTER_REPORT_IMAGE (и пересобери).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
set -a; . "$HERE/../../cluster.env"; set +a
echo "образ: $CLUSTER_REPORT_IMAGE (Claude Code $CLAUDE_CODE_VERSION, alpine/k8s $ALPINE_K8S_VERSION)"
docker build --pull -t "$CLUSTER_REPORT_IMAGE" \
  --build-arg "ALPINE_K8S_VERSION=$ALPINE_K8S_VERSION" --build-arg "CLAUDE_CODE_VERSION=$CLAUDE_CODE_VERSION" "$HERE"
echo "проверка внутри образа:"
docker run --rm --entrypoint sh "$CLUSTER_REPORT_IMAGE" -c 'claude --version; kubectl version --client | head -1; jq --version; curl --version | head -1; bash --version | head -1; python3 --version'
if [ "${PUSH:-0}" = 1 ]; then
  docker push "$CLUSTER_REPORT_IMAGE"
else
  echo "локально собрано; в реестр: PUSH=1 $0"
fi
