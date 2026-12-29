# Образ недельных заданий (cluster-report и version-watch): kubectl + curl + jq + bash + python3 (основа alpine/k8s) и Claude Code. Секретов в образе нет (токен подписки приходит из Secret кластера),
# но проект GitLab homelab/cluster-report приватный: nas тянет образ с pull-секретом registry-pull. Сборка и публикация — build.sh (версии берутся из cluster.env).
ARG ALPINE_K8S_VERSION
FROM alpine/k8s:${ALPINE_K8S_VERSION}
ARG CLAUDE_CODE_VERSION
# python3 — для apps/version-watch (check.py, только стандартная библиотека). libgcc/libstdc++/ripgrep — требование Claude Code на Alpine (musl); системный ripgrep вместо встроенного.
# npm 12 по умолчанию блокирует postinstall-скрипты, а Claude Code ставит нативный бинарник именно им — запускаем install.cjs вручную.
RUN apk add --no-cache nodejs npm python3 libgcc libstdc++ ripgrep \
 && npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && node "$(npm root -g)/@anthropic-ai/claude-code/install.cjs" \
 && npm cache clean --force \
 && claude --version
# непривилегированный пользователь; HOME и /tmp в поде — emptyDir (корневая ФС только на чтение)
RUN adduser -D -u 10001 report
USER 10001
ENV USE_BUILTIN_RIPGREP=0 DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 DISABLE_TELEMETRY=1 HOME=/work
WORKDIR /work
