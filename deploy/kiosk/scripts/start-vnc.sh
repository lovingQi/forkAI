#!/usr/bin/env bash
# 开机常驻 Vino VNC 服务：应用免确认/全网卡/密码配置后前台拉起 vino-server，由 systemd --user 保活。
set -euo pipefail

ENV_FILE="/etc/forkai-kiosk/kiosk.env"
if [ -f "$ENV_FILE" ]; then
  # shellcheck source=/dev/null
  . "$ENV_FILE"
fi

VNC_PASSWORD="${VNC_PASSWORD:-133233}"
# 空字符串表示监听所有网卡（eth0 / wlan0 等均可连）
VNC_INTERFACE="${VNC_INTERFACE:-}"
VINO_BIN="/usr/lib/vino/vino-server"

UID_NUM="$(id -u)"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/${UID_NUM}}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=${XDG_RUNTIME_DIR}/bus}"
export DISPLAY="${DISPLAY:-:0}"

if [ -z "${XAUTHORITY:-}" ]; then
  if [ -f "${XDG_RUNTIME_DIR}/gdm/Xauthority" ]; then
    export XAUTHORITY="${XDG_RUNTIME_DIR}/gdm/Xauthority"
  elif [ -f "${HOME}/.Xauthority" ]; then
    export XAUTHORITY="${HOME}/.Xauthority"
  fi
fi

log() { echo "[forkai-vnc] $*"; }

[ -x "$VINO_BIN" ] || { log "未找到 ${VINO_BIN}"; exit 1; }

if [ "${#VNC_PASSWORD}" -lt 1 ] || [ "${#VNC_PASSWORD}" -gt 8 ]; then
  log "VNC 密码长度必须为 1~8 位"
  exit 1
fi

# 等待 X11 socket 就绪
for _ in $(seq 1 30); do
  [ -S /tmp/.X11-unix/X0 ] && break
  sleep 1
done

# 写入 Vino 配置
gsettings set org.gnome.Vino prompt-enabled false
gsettings set org.gnome.Vino require-encryption false
gsettings set org.gnome.Vino view-only false
gsettings set org.gnome.Vino authentication-methods "['vnc']"
gsettings set org.gnome.Vino vnc-password "$(printf '%s' "$VNC_PASSWORD" | base64 -w 0)"
gsettings set org.gnome.Vino network-interface "$VNC_INTERFACE"
gsettings set org.gnome.Vino notify-on-connect false || true
gsettings set org.gnome.Vino lock-screen-on-disconnect false || true
gsettings set org.gnome.Vino icon-visibility 'never' || true

# 停掉可能由系统自带 unit 启动的旧 vino-server，避免 5900 冲突
systemctl --user stop vino-server.service 2>/dev/null || true
pkill -u "$UID_NUM" -x vino-server 2>/dev/null || true
sleep 0.5

log "启动 vino-server（网卡='${VNC_INTERFACE:-ALL}', 端口=5900）"
exec "$VINO_BIN"
