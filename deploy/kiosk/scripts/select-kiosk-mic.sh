#!/usr/bin/env bash
# 自动将科大讯飞 USB 麦克风设为 PulseAudio 默认输入源，取消静音，并迁移活跃录音流。
# 用法: select-kiosk-mic.sh [--wait SECONDS]
set -euo pipefail

ENV_FILE="/etc/forkai-kiosk/kiosk.env"
if [ -f "$ENV_FILE" ]; then
  # shellcheck source=/dev/null
  . "$ENV_FILE"
fi

MIC_PATTERN="${MIC_PATTERN:-AIUI-USB-MC|XF_AIUI|usb-XF_|iFLYTEK}"
SPEAKER_VOLUME="${SPEAKER_VOLUME:-80%}"
WAIT_SEC=15
SET_VOLUME=0

while [ $# -gt 0 ]; do
  case "$1" in
    --wait)
      WAIT_SEC="${2:-15}"
      shift 2
      ;;
    --set-volume)
      SET_VOLUME=1
      shift
      ;;
    *)
      shift
      ;;
  esac
done

UID_NUM="$(id -u)"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/${UID_NUM}}"
export PULSE_RUNTIME_PATH="${PULSE_RUNTIME_PATH:-${XDG_RUNTIME_DIR}/pulse}"

log() { echo "[forkai-mic] $*"; }

find_target_source() {
  pactl list short sources 2>/dev/null \
    | awk '$2 !~ /\.monitor$/ { print $2 }' \
    | grep -iE "$MIC_PATTERN" \
    | head -n 1 || true
}

if ! command -v pactl >/dev/null 2>&1; then
  log "未找到 pactl，跳过麦克风切换"
  exit 0
fi

TARGET=""
DEADLINE=$(( $(date +%s) + WAIT_SEC ))
while true; do
  if pactl info >/dev/null 2>&1; then
    TARGET="$(find_target_source)"
    if [ -n "$TARGET" ]; then
      break
    fi
  fi
  if [ "$(date +%s)" -ge "$DEADLINE" ]; then
    break
  fi
  sleep 1
done

if [ "$SET_VOLUME" = "1" ] && [ -n "$SPEAKER_VOLUME" ] && pactl info >/dev/null 2>&1; then
  pactl set-sink-mute @DEFAULT_SINK@ 0 2>/dev/null || true
  pactl set-sink-volume @DEFAULT_SINK@ "$SPEAKER_VOLUME" 2>/dev/null || true
  log "已设置默认扬声器音量: ${SPEAKER_VOLUME}"
fi

if [ -z "$TARGET" ]; then
  log "在 ${WAIT_SEC}s 内未找到匹配 '${MIC_PATTERN}' 的输入源，保留当前默认源"
  pactl info 2>/dev/null | grep -E 'Default Source' || true
  exit 0
fi

pactl set-default-source "$TARGET"
pactl set-source-mute "$TARGET" 0 || true

# 将已在运行的录音流切换到目标麦克风（例如 USB 热插拔恢复后）
while read -r idx _rest; do
  [ -n "${idx:-}" ] || continue
  pactl move-source-output "$idx" "$TARGET" 2>/dev/null || true
done < <(pactl list short source-outputs 2>/dev/null || true)

log "已锁定默认麦克风: ${TARGET}"
