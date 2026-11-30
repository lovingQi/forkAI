#!/bin/bash
# 在叉车车上执行，共享当前 :0 桌面。
# 用法:
#   bash enable-vino-desktop.sh        # 启动，密码默认 133233
#   bash enable-vino-desktop.sh stop   # 关闭
# 请从 MobaXterm SSH 登录后执行。脚本按本次 SSH 进来的地址选择网卡。

set -u

VNC_PASSWORD="133233"
VINO_BIN="/usr/lib/vino/vino-server"

UID_NUM="$(id -u)"
export XDG_RUNTIME_DIR="/run/user/${UID_NUM}"
export DBUS_SESSION_BUS_ADDRESS="unix:path=${XDG_RUNTIME_DIR}/bus"
export DISPLAY=":0"

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  echo "用法: bash $0 [stop]"
  exit 0
fi

if [[ ! -S "${XDG_RUNTIME_DIR}/bus" ]]; then
  echo "找不到用户会话总线 ${XDG_RUNTIME_DIR}/bus，请先在车上登录图形桌面后再执行。"
  exit 1
fi

if [[ ! -S /tmp/.X11-unix/X0 ]]; then
  echo "找不到 :0 桌面。"
  exit 1
fi

if [[ -f "${XDG_RUNTIME_DIR}/gdm/Xauthority" ]]; then
  export XAUTHORITY="${XDG_RUNTIME_DIR}/gdm/Xauthority"
elif [[ -f "${HOME}/.Xauthority" ]]; then
  export XAUTHORITY="${HOME}/.Xauthority"
else
  echo "找不到 Xauthority。"
  exit 1
fi

if [[ ! -x "$VINO_BIN" ]]; then
  echo "未安装 vino：${VINO_BIN} 不存在。"
  exit 1
fi

stop_vino() {
  systemctl --user stop vino-server || true
  pkill -f "$VINO_BIN" || true
  sleep 1
  if ss -lnt | awk '$4 ~ /:5900$/ { found = 1 } END { exit !found }'; then
    echo "5900 仍在监听。"
    exit 1
  fi
  echo "vino 已停止，5900 已关闭。"
}

if [[ "${1:-}" == "stop" ]]; then
  stop_vino
  exit 0
fi

if [[ $# -gt 0 ]]; then
  echo "不认识的参数: $1"
  echo "用法: bash $0 [stop]"
  exit 1
fi

if [[ ${#VNC_PASSWORD} -lt 1 || ${#VNC_PASSWORD} -gt 8 ]]; then
  echo "VNC 密码长度必须是 1 到 8 个字符。"
  exit 1
fi

if [[ -z "${SSH_CONNECTION:-}" ]]; then
  echo "没有 SSH_CONNECTION。请从 MobaXterm SSH 登录后执行。"
  exit 1
fi

SERVER_IP="$(awk '{ print $3 }' <<<"$SSH_CONNECTION")"
IFACE="$(ip -4 -o addr show to "$SERVER_IP" | awk '{ print $2; exit }')"
if [[ -z "$IFACE" ]]; then
  echo "地址 ${SERVER_IP} 上没有找到网卡。"
  exit 1
fi

gsettings set org.gnome.Vino prompt-enabled false
gsettings set org.gnome.Vino require-encryption false
gsettings set org.gnome.Vino view-only false
gsettings set org.gnome.Vino authentication-methods "['vnc']"
gsettings set org.gnome.Vino vnc-password "$(printf '%s' "$VNC_PASSWORD" | base64 -w 0)"
gsettings set org.gnome.Vino network-interface "$IFACE"

got_prompt="$(gsettings get org.gnome.Vino prompt-enabled)"
got_enc="$(gsettings get org.gnome.Vino require-encryption)"
got_view="$(gsettings get org.gnome.Vino view-only)"
got_auth="$(gsettings get org.gnome.Vino authentication-methods)"
got_iface="$(gsettings get org.gnome.Vino network-interface)"

if [[ "$got_prompt" != "false" || "$got_enc" != "false" || "$got_view" != "false" || "$got_auth" != "['vnc']" || "$got_iface" != "'${IFACE}'" ]]; then
  echo "配置核对失败。"
  echo "prompt-enabled=${got_prompt}"
  echo "require-encryption=${got_enc}"
  echo "view-only=${got_view}"
  echo "authentication-methods=${got_auth}"
  echo "network-interface=${got_iface}"
  exit 1
fi

systemctl --user restart vino-server || true
sleep 1
if [[ "$(systemctl --user is-active vino-server 2>/dev/null || true)" != "active" ]]; then
  nohup "$VINO_BIN" >/tmp/vino-server.log 2>&1 &
  sleep 1
fi

if ! ss -lnt | awk '$4 ~ /:5900$/ { found = 1 } END { exit !found }'; then
  echo "5900 未监听。查看 /tmp/vino-server.log"
  exit 1
fi

echo "vino 已启动"
echo "网卡: ${IFACE}"
echo "VNC Viewer 地址: ${SERVER_IP}:5900"
echo "密码: ${VNC_PASSWORD}"
echo "未加密提示出现时选择继续。"
