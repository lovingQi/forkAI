#!/usr/bin/env bash
# 受限只读 helper：由 root 拥有（0755），供 kiosk 桌面用户通过最小权限 sudoers 读取 kiosk.token。
# 不接受外部路径参数，目标仓库路径仅来自 root 拥有的 /etc/forkai-kiosk/kiosk.env。
set -euo pipefail

ENV_FILE="/etc/forkai-kiosk/kiosk.env"
[ -f "$ENV_FILE" ] || { echo "missing $ENV_FILE" >&2; exit 1; }
# shellcheck source=/dev/null
. "$ENV_FILE"

FORKAI_DIR="${FORKAI_DIR:-/home/ucore/easyfork}"
TOKEN_FILE="${FORKAI_DIR}/services/core/data/console/kiosk.token"

if [ -L "$TOKEN_FILE" ] || [ ! -f "$TOKEN_FILE" ]; then
  echo "kiosk.token not ready: $TOKEN_FILE" >&2
  exit 1
fi

TOKEN="$(tr -d ' \t\r\n' < "$TOKEN_FILE")"
[ -n "$TOKEN" ] || { echo "kiosk.token is empty" >&2; exit 1; }
printf '%s\n' "$TOKEN"
