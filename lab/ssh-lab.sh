#!/bin/bash
# ssh в лабораторную копию ТОЛЬКО через NAS и netns t31 (настоящий m.example.com не затрагивается).
# ключ/пользователь берутся из ~/.ssh/config для m.example.com
exec ssh -o ProxyCommand="ssh -o BatchMode=yes nas.example.com sudo ip netns exec t31 nc 203.0.113.10 22" \
  -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR "${LAB_HOST:-m.example.com}" "$@"
