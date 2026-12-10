#!/usr/bin/env bash
# 等待 jarvis-g 的 PulseAudio 播放流出现后，单独将其应用音量调至 JARVIS_VOLUME（默认 50%），
# 避免车端报警/提示音过响压过车载屏语音播报。PulseAudio module-stream-restore 会持久化该音量。
# 用法: set-jarvis-volume.sh [--wait SECONDS]
set -euo pipefail

ENV_FILE="/etc/forkai-kiosk/kiosk.env"
if [ -f "$ENV_FILE" ]; then
  # shellcheck source=/dev/null
  . "$ENV_FILE"
fi

JARVIS_VOLUME="${JARVIS_VOLUME:-50%}"
WAIT_SEC=90

while [ $# -gt 0 ]; do
  case "$1" in
    --wait)
      WAIT_SEC="${2:-90}"
      shift 2
      ;;
    *)
      shift
      ;;
  esac
done

[ -n "$JARVIS_VOLUME" ] || exit 0
command -v pactl >/dev/null 2>&1 || exit 0

UID_NUM="$(id -u)"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/${UID_NUM}}"
export PULSE_RUNTIME_PATH="${PULSE_RUNTIME_PATH:-${XDG_RUNTIME_DIR}/pulse}"

log() { echo "[forkai-jarvis-vol] $*"; }

find_jarvis_sink_inputs() {
  pactl list sink-inputs 2>/dev/null | awk '
    /^Sink Input #[0-9]+/ {
      id = $3
      sub(/^#/, "", id)
      cur = id
    }
    /application\.process\.binary = "jarvis-g"/ || /application\.name = "ALSA plug-in \[jarvis-g\]"/ {
      if (cur != "") {
        print cur
        cur = ""
      }
    }
  ' || true
}

IDS=""
DEADLINE=$(( $(date +%s) + WAIT_SEC ))
while true; do
  if pactl info >/dev/null 2>&1; then
    IDS="$(find_jarvis_sink_inputs)"
    if [ -n "$IDS" ]; then
      break
    fi
  fi
  if [ "$(date +%s)" -ge "$DEADLINE" ]; then
    break
  fi
  sleep 2
done

if [ -z "$IDS" ]; then
  log "在 ${WAIT_SEC}s 内未发现 jarvis-g 音频流，跳过"
  exit 0
fi

for id in $IDS; do
  pactl set-sink-input-volume "$id" "$JARVIS_VOLUME" 2>/dev/null || true
  log "已将 jarvis-g 音频流 #${id} 音量设为 ${JARVIS_VOLUME}"
done
