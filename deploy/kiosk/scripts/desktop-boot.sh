#!/usr/bin/env bash
# 图形桌面登录入口（由 ~/.config/autostart/forkai-desktop-boot.desktop 触发）：
# 1. 关闭息屏、锁屏、自动休眠与 X11 DPMS
# 2. 将当前 X11 图形环境变量导入 systemd --user
# 3. 启动麦克风锁定、VNC 常驻与车载屏 Kiosk 三个用户级服务
set -euo pipefail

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

# 1. 禁用锁屏、息屏与休眠（车载屏需常亮；Openbox 下 gsettings 忽略错误）
gsettings set org.gnome.desktop.session idle-delay 0 2>/dev/null || true
gsettings set org.gnome.desktop.screensaver lock-enabled false 2>/dev/null || true
gsettings set org.gnome.desktop.screensaver idle-activation-enabled false 2>/dev/null || true
gsettings set org.gnome.desktop.screensaver ubuntu-lock-on-suspend false 2>/dev/null || true
gsettings set org.gnome.settings-daemon.plugins.power idle-dim false 2>/dev/null || true
gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type 'nothing' 2>/dev/null || true
gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-battery-type 'nothing' 2>/dev/null || true

if command -v xset >/dev/null 2>&1; then
  xset s off -dpms s noblank 2>/dev/null || true
fi

# 2. 将当前图形会话环境同步给 systemd --user
systemctl --user import-environment \
  DISPLAY XAUTHORITY DBUS_SESSION_BUS_ADDRESS XDG_RUNTIME_DIR XDG_CURRENT_DESKTOP 2>/dev/null || true

systemctl --user daemon-reload 2>/dev/null || true

# 3. 依次触发麦克风锁定、VNC 常驻与全屏 Kiosk
systemctl --user start --no-block forkai-mic.service || true
systemctl --user start --no-block forkai-vnc.service || true
systemctl --user start --no-block forkai-kiosk.service || true

# 4. 异步等待 jarvis-g 音频流上线后将其应用音量对齐至配置值（不阻塞桌面启动）
if [ -x /usr/local/lib/forkai-kiosk/set-jarvis-volume.sh ]; then
  nohup /usr/local/lib/forkai-kiosk/set-jarvis-volume.sh --wait 90 >/dev/null 2>&1 &
fi
