#!/usr/bin/env bash
# 由 udev 在 USB 声卡接入时异步触发，将指定桌面用户的默认麦克风切回科大讯飞。
set -euo pipefail

ENV_FILE="/etc/forkai-kiosk/kiosk.env"
[ -f "$ENV_FILE" ] || exit 0
# shellcheck source=/dev/null
. "$ENV_FILE"

KIOSK_USER="${KIOSK_USER:-ucore}"
KIOSK_UID="$(id -u "$KIOSK_USER" 2>/dev/null || true)"
[ -n "$KIOSK_UID" ] || exit 0

# 等待 PulseAudio 完成新 USB 声卡加载
sleep 2
[ -S "/run/user/${KIOSK_UID}/pulse/native" ] || exit 0

su -s /bin/bash "$KIOSK_USER" -c \
  "XDG_RUNTIME_DIR=/run/user/${KIOSK_UID} /usr/local/lib/forkai-kiosk/select-kiosk-mic.sh --wait 5" \
  >/dev/null 2>&1 || true
