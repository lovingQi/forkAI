#!/usr/bin/env bash
# 轻量无合成 X11 会话入口（Openbox，替代 gnome-shell，消除无 GPU 车机 llvmpipe 软渲染 120%+ CPU 占用）
set -euo pipefail

UID_NUM="$(id -u)"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/${UID_NUM}}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=${XDG_RUNTIME_DIR}/bus}"
export DISPLAY="${DISPLAY:-:0}"
export XDG_CURRENT_DESKTOP="Openbox"

if [ -z "${XAUTHORITY:-}" ]; then
  if [ -f "${XDG_RUNTIME_DIR}/gdm/Xauthority" ]; then
    export XAUTHORITY="${XDG_RUNTIME_DIR}/gdm/Xauthority"
  elif [ -f "${HOME}/.Xauthority" ]; then
    export XAUTHORITY="${HOME}/.Xauthority"
  fi
fi

# 1. 自动设置最佳屏幕分辨率（避免无 GNOME Mutter 时 Xorg 落到 800x600@75Hz）
if [ -x /usr/local/lib/forkai-kiosk/configure-display.sh ]; then
  /usr/local/lib/forkai-kiosk/configure-display.sh || true
fi

# 2. 关闭 X11 屏保、DPMS 息屏，设置纯深色底避免闪白
if command -v xset >/dev/null 2>&1; then
  xset s off -dpms s noblank 2>/dev/null || true
fi
if command -v xsetroot >/dev/null 2>&1; then
  xsetroot -solid "#0f172a" 2>/dev/null || true
fi

# 2. 确保用户级 PulseAudio 就绪（替代 GNOME 会话自动拉起）
systemctl --user import-environment \
  DISPLAY XAUTHORITY DBUS_SESSION_BUS_ADDRESS XDG_RUNTIME_DIR XDG_CURRENT_DESKTOP 2>/dev/null || true
systemctl --user start --no-block pulseaudio.socket pulseaudio.service 2>/dev/null || true

# 3. 启动轻量无合成窗口管理器 Openbox
openbox &
OB_PID=$!

# 等待 Openbox 就绪（最多 10s）
for _ in $(seq 1 20); do
  if command -v xprop >/dev/null 2>&1; then
    if xprop -root _NET_SUPPORTING_WM_CHECK >/dev/null 2>&1; then
      break
    fi
  else
    sleep 1
    break
  fi
  sleep 0.5
done

# 4. 触发统一的桌面引导脚本（拉起 forkai-mic / forkai-vnc / forkai-kiosk 与 jarvis 音量对齐）
if [ -x /usr/local/lib/forkai-kiosk/desktop-boot.sh ]; then
  /usr/local/lib/forkai-kiosk/desktop-boot.sh || true
fi

# 5. 前台等待 Openbox 退出以维持 X 会话生命周期
wait "$OB_PID"
