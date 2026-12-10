#!/usr/bin/env bash
# forkAI 车载屏一键开机自启安装/卸载脚本（Ubuntu 20.04 GNOME/GDM3 + X11）
#
# 功能：
#   1. 配置 GDM3 免密自动登录指定桌面用户（强制 X11 :0）并关闭锁屏/息屏
#   2. 锁定科大讯飞 USB 麦克风为默认输入源（开机 + USB 热插拔自动恢复）
#   3. 配置 Vino VNC 开机常驻，监听全部网卡，密码可配置（默认 133233）
#   4. 配置车载屏浏览器全屏 Kiosk 开机自启与崩溃保活（默认优先原生 Firefox，兼容 Chromium）
#   5. 通过受限只读 helper 动态读取 kiosk.token，不硬编码口令、不放宽原文件 0600 权限
#
# 用法：
#   sudo bash deploy/kiosk/install-kiosk.sh
#   sudo KIOSK_USER=ucore VNC_PASSWORD=133233 KIOSK_BROWSER=auto bash deploy/kiosk/install-kiosk.sh
#   sudo bash deploy/kiosk/install-kiosk.sh --uninstall
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_FORKAI_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"

DEFAULT_USER="${SUDO_USER:-ucore}"
if [ "$DEFAULT_USER" = "root" ] || [ -z "$DEFAULT_USER" ]; then
  DEFAULT_USER="ucore"
fi

KIOSK_USER="${KIOSK_USER:-$DEFAULT_USER}"
FORKAI_DIR="${FORKAI_DIR:-$DEFAULT_FORKAI_DIR}"
FORKAI_PORT="${FORKAI_PORT:-19000}"
VNC_PASSWORD="${VNC_PASSWORD:-133233}"
# 空字符串表示监听所有网卡；如仅需单网卡可传 VNC_INTERFACE=wlan0
VNC_INTERFACE="${VNC_INTERFACE:-}"
# auto（默认优先原生 Firefox，其次原生 Chromium）| firefox | chromium
KIOSK_BROWSER="${KIOSK_BROWSER:-auto}"
MIC_PATTERN="${MIC_PATTERN:-AIUI-USB-MC|XF_AIUI|usb-XF_|iFLYTEK}"
SPEAKER_VOLUME="${SPEAKER_VOLUME:-80%}"
JARVIS_VOLUME="${JARVIS_VOLUME:-50%}"
# 1=自动将 ALSA default 路由到 PulseAudio 并为 urobot.service 注入会话环境，避免 jarvis-g 独占 hw:0
SHARE_ALSA_PULSE="${SHARE_ALSA_PULSE:-1}"

LIB_DIR="/usr/local/lib/forkai-kiosk"
ENV_DIR="/etc/forkai-kiosk"
ENV_FILE="${ENV_DIR}/kiosk.env"
TOKEN_HELPER="/usr/local/bin/forkai-read-kiosk-token"
SUDOERS_FILE="/etc/sudoers.d/forkai-kiosk"
UDEV_RULE="/etc/udev/rules.d/99-forkai-mic.rules"
GDM_CONF="/etc/gdm3/custom.conf"
GDM_BAK="/etc/gdm3/custom.conf.forkai.bak"
ASOUND_CONF="/etc/asound.conf"
ASOUND_BAK="/etc/asound.conf.forkai.bak"
UROBOT_DROPIN_DIR="/etc/systemd/system/urobot.service.d"
UROBOT_DROPIN="${UROBOT_DROPIN_DIR}/forkai-pulseaudio.conf"

log()  { echo -e "\033[1;32m[kiosk-install]\033[0m $*"; }
warn() { echo -e "\033[1;33m[kiosk-install][warn]\033[0m $*"; }
die()  { echo -e "\033[1;31m[kiosk-install][error]\033[0m $*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "请使用 root 或 sudo 运行"

KIOSK_HOME="$(getent passwd "$KIOSK_USER" | cut -d: -f6 || true)"
[ -n "$KIOSK_HOME" ] && [ -d "$KIOSK_HOME" ] || die "找不到桌面用户或主目录: ${KIOSK_USER}"
KIOSK_GROUP="$(id -gn "$KIOSK_USER")"

uninstall_all() {
  log "开始卸载 forkAI 车载屏开机自启配置（用户: ${KIOSK_USER}）..."

  # 停止用户级服务（若当前会话存在）
  local uid_num
  uid_num="$(id -u "$KIOSK_USER")"
  if [ -S "/run/user/${uid_num}/bus" ]; then
    su -s /bin/bash "$KIOSK_USER" -c \
      "XDG_RUNTIME_DIR=/run/user/${uid_num} DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/${uid_num}/bus systemctl --user stop forkai-kiosk.service forkai-vnc.service forkai-mic.service 2>/dev/null || true" || true
  fi

  rm -f \
    "${KIOSK_HOME}/.config/autostart/forkai-desktop-boot.desktop" \
    "${KIOSK_HOME}/.config/systemd/user/forkai-mic.service" \
    "${KIOSK_HOME}/.config/systemd/user/forkai-vnc.service" \
    "${KIOSK_HOME}/.config/systemd/user/forkai-kiosk.service" \
    "$UDEV_RULE" \
    "$SUDOERS_FILE" \
    "$TOKEN_HELPER" \
    "$ENV_FILE"
  rm -rf "$LIB_DIR" "$ENV_DIR"

  if [ -f "$GDM_BAK" ]; then
    cp "$GDM_BAK" "$GDM_CONF"
    rm -f "$GDM_BAK"
    log "已还原 ${GDM_CONF}"
  else
    warn "未找到 ${GDM_BAK}，跳过 GDM 配置还原"
  fi

  if [ -f "$ASOUND_BAK" ]; then
    cp "$ASOUND_BAK" "$ASOUND_CONF"
    rm -f "$ASOUND_BAK"
    log "已还原 ${ASOUND_CONF}"
  elif [ -f "$ASOUND_CONF" ] && grep -q 'forkAI kiosk' "$ASOUND_CONF" 2>/dev/null; then
    rm -f "$ASOUND_CONF"
    log "已移除 ${ASOUND_CONF}"
  fi

  if [ -f "$UROBOT_DROPIN" ]; then
    rm -f "$UROBOT_DROPIN"
    rmdir "$UROBOT_DROPIN_DIR" 2>/dev/null || true
    systemctl daemon-reload 2>/dev/null || true
    log "已移除 ${UROBOT_DROPIN}"
  fi

  udevadm control --reload-rules 2>/dev/null || true
  if [ -S "/run/user/${uid_num}/bus" ]; then
    su -s /bin/bash "$KIOSK_USER" -c \
      "XDG_RUNTIME_DIR=/run/user/${uid_num} DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/${uid_num}/bus systemctl --user daemon-reload 2>/dev/null || true" || true
  fi

  log "卸载完成。重启后恢复原登录方式。"
  exit 0
}

if [ "${1:-}" = "--uninstall" ]; then
  uninstall_all
elif [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  sed -n '2,17p' "$0"
  exit 0
fi

# ---------- 1. 前置校验 ----------
if [ "${#VNC_PASSWORD}" -lt 1 ] || [ "${#VNC_PASSWORD}" -gt 8 ]; then
  die "VNC_PASSWORD 长度必须为 1~8 位（Vino 协议限制）"
fi
[ -f "$GDM_CONF" ] || die "未找到 ${GDM_CONF}（当前脚本仅支持 GDM3）"
[ -x /usr/lib/vino/vino-server ] || warn "未检测到 /usr/lib/vino/vino-server，VNC 服务将无法启动（请安装 vino）"

case "$KIOSK_BROWSER" in
  auto|firefox|chromium) ;;
  *) die "不支持的 KIOSK_BROWSER=${KIOSK_BROWSER}（仅支持 auto|firefox|chromium）" ;;
esac

# ---------- 2. 安装独立运行时脚本到 /usr/local/lib/forkai-kiosk ----------
log "安装运行时脚本到 ${LIB_DIR}"
install -d -m 0755 "$LIB_DIR"
for f in desktop-boot.sh select-kiosk-mic.sh set-jarvis-volume.sh udev-mic-trigger.sh start-vnc.sh start-kiosk.sh; do
  install -m 0755 -o root -g root "${SCRIPT_DIR}/scripts/${f}" "${LIB_DIR}/${f}"
done
install -m 0755 -o root -g root "${SCRIPT_DIR}/scripts/read-kiosk-token.sh" "$TOKEN_HELPER"

# ---------- 3. 写入 root 拥有的环境配置文件（防止桌面用户篡改路径）----------
log "写入配置文件 ${ENV_FILE}"
install -d -m 0750 -o root -g "$KIOSK_GROUP" "$ENV_DIR"
cat > "$ENV_FILE" <<EOF
# 由 deploy/kiosk/install-kiosk.sh 生成
KIOSK_USER=$(printf '%q' "$KIOSK_USER")
FORKAI_DIR=$(printf '%q' "$FORKAI_DIR")
FORKAI_PORT=$(printf '%q' "$FORKAI_PORT")
VNC_PASSWORD=$(printf '%q' "$VNC_PASSWORD")
VNC_INTERFACE=$(printf '%q' "$VNC_INTERFACE")
KIOSK_BROWSER=$(printf '%q' "$KIOSK_BROWSER")
MIC_PATTERN=$(printf '%q' "$MIC_PATTERN")
SPEAKER_VOLUME=$(printf '%q' "$SPEAKER_VOLUME")
JARVIS_VOLUME=$(printf '%q' "$JARVIS_VOLUME")
EOF
chown root:"$KIOSK_GROUP" "$ENV_FILE"
chmod 0640 "$ENV_FILE"

# ---------- 4. 配置最小权限 sudoers（仅允许无密码读取 kiosk.token）----------
log "配置受限 sudoers: ${SUDOERS_FILE}"
TMP_SUDO="$(mktemp)"
cat > "$TMP_SUDO" <<EOF
# 允许车载屏桌面用户只读获取 kiosk.token，不放宽其他权限
${KIOSK_USER} ALL=(root) NOPASSWD: ${TOKEN_HELPER}
EOF
visudo -cf "$TMP_SUDO" >/dev/null || { rm -f "$TMP_SUDO"; die "sudoers 语法校验失败"; }
install -m 0440 -o root -g root "$TMP_SUDO" "$SUDOERS_FILE"
rm -f "$TMP_SUDO"

# ---------- 5. 配置 GDM3 自动登录与强制 X11 ----------
log "配置 GDM3 自动登录（用户=${KIOSK_USER}，WaylandEnable=false）"
if [ ! -f "$GDM_BAK" ]; then
  cp -a "$GDM_CONF" "$GDM_BAK"
  log "已备份原配置到 ${GDM_BAK}"
fi

python3 - "$GDM_CONF" "$KIOSK_USER" <<'PY'
import re
import sys
from pathlib import Path

conf_path = Path(sys.argv[1])
user = sys.argv[2]
lines = conf_path.read_text(encoding="utf-8").splitlines()

out = []
in_daemon = False
found_daemon = False
managed_re = re.compile(r"^\s*#?\s*(WaylandEnable|AutomaticLoginEnable|AutomaticLogin)\s*=")

def emit_managed(dst):
    dst.append("WaylandEnable=false")
    dst.append("AutomaticLoginEnable=true")
    dst.append(f"AutomaticLogin={user}")

for line in lines:
    stripped = line.strip()
    if stripped.startswith("[") and stripped.endswith("]"):
        if in_daemon:
            emit_managed(out)
            in_daemon = False
        out.append(line)
        if stripped == "[daemon]":
            in_daemon = True
            found_daemon = True
        continue
    if in_daemon and managed_re.match(line):
        continue
    out.append(line)

if in_daemon:
    emit_managed(out)
elif not found_daemon:
    out.append("")
    out.append("[daemon]")
    emit_managed(out)

conf_path.write_text("\n".join(out) + "\n", encoding="utf-8")
PY

# ---------- 6. 配置 udev 规则（USB 麦克风热插拔自动切回科大讯飞）----------
log "安装 USB 麦克风 udev 规则: ${UDEV_RULE}"
cat > "$UDEV_RULE" <<'EOF'
ACTION=="add", SUBSYSTEM=="sound", KERNEL=="controlC*", RUN+="/bin/sh -c '/usr/local/lib/forkai-kiosk/udev-mic-trigger.sh >/dev/null 2>&1 &'"
EOF
chmod 0644 "$UDEV_RULE"
udevadm control --reload-rules 2>/dev/null || true

# ---------- 6b. 配置 ALSA 走 PulseAudio 混音，避免 jarvis-g 独占 hw:0 阻塞浏览器录音与 TTS ----------
if [ "$SHARE_ALSA_PULSE" = "1" ]; then
  log "配置 ALSA 默认走 PulseAudio 混音: ${ASOUND_CONF}"
  if [ -f "$ASOUND_CONF" ] && [ ! -f "$ASOUND_BAK" ]; then
    cp -a "$ASOUND_CONF" "$ASOUND_BAK"
    log "已备份原配置到 ${ASOUND_BAK}"
  fi
  cat > "$ASOUND_CONF" <<'EOF'
# 由 deploy/kiosk/install-kiosk.sh 生成（forkAI kiosk）
# 让 ALSA default（如 jarvis-g / SDL2）经由 PulseAudio 混音输出，避免独占 hw:0 导致浏览器无法录音和播报
pcm.!default {
    type pulse
    fallback "sysdefault"
    hint {
        show on
        description "Default ALSA Output (PulseAudio)"
    }
}

ctl.!default {
    type pulse
    fallback "sysdefault"
}
EOF
  chmod 0644 "$ASOUND_CONF"

  if [ -f /lib/systemd/system/urobot.service ] || [ -f /etc/systemd/system/urobot.service ]; then
    KIOSK_UID="$(id -u "$KIOSK_USER")"
    log "为 urobot.service 注入 PulseAudio 会话环境: ${UROBOT_DROPIN}"
    install -d -m 0755 "$UROBOT_DROPIN_DIR"
    cat > "$UROBOT_DROPIN" <<EOF
# 由 deploy/kiosk/install-kiosk.sh 生成，允许 jarvis-g 通过 PulseAudio 与车载屏共享扬声器
[Service]
Environment=XDG_RUNTIME_DIR=/run/user/${KIOSK_UID}
Environment=PULSE_SERVER=unix:/run/user/${KIOSK_UID}/pulse/native
Environment=PULSE_COOKIE=${KIOSK_HOME}/.config/pulse/cookie
EOF
    chmod 0644 "$UROBOT_DROPIN"
    systemctl daemon-reload
  fi
fi

# ---------- 7. 安装用户级 systemd 服务与桌面自启动入口 ----------
log "安装用户级 systemd 单元与桌面 autostart 入口（用户=${KIOSK_USER}）"
USER_SYSTEMD_DIR="${KIOSK_HOME}/.config/systemd/user"
USER_AUTOSTART_DIR="${KIOSK_HOME}/.config/autostart"

install -d -m 0755 -o "$KIOSK_USER" -g "$KIOSK_GROUP" \
  "${KIOSK_HOME}/.config" \
  "${KIOSK_HOME}/.config/systemd" \
  "$USER_SYSTEMD_DIR" \
  "$USER_AUTOSTART_DIR"

for unit in forkai-mic.service forkai-vnc.service forkai-kiosk.service; do
  install -m 0644 -o "$KIOSK_USER" -g "$KIOSK_GROUP" \
    "${SCRIPT_DIR}/templates/${unit}" "${USER_SYSTEMD_DIR}/${unit}"
done

install -m 0644 -o "$KIOSK_USER" -g "$KIOSK_GROUP" \
  "${SCRIPT_DIR}/templates/forkai-desktop-boot.desktop" \
  "${USER_AUTOSTART_DIR}/forkai-desktop-boot.desktop"

log "安装完成！"
log "配置摘要："
log "  - 自动登录用户: ${KIOSK_USER} (X11 :0)"
log "  - 仓库目录:     ${FORKAI_DIR} (端口 ${FORKAI_PORT})"
log "  - 浏览器策略:   ${KIOSK_BROWSER}"
log "  - VNC 监听:     ${VNC_INTERFACE:-全部网卡}:5900"
log "  - 麦克风匹配:   ${MIC_PATTERN}"
log "  - 默认扬声器:   ${SPEAKER_VOLUME}（ALSA 走 PulseAudio 混音=${SHARE_ALSA_PULSE}，jarvis-g 音量=${JARVIS_VOLUME}）"
log "后续操作：重启系统（sudo reboot）或重启 gdm3（sudo systemctl restart gdm3）即可生效。"
log "现场调试：SSH 登录后可用 systemctl --user status|restart|stop forkai-kiosk forkai-vnc forkai-mic"
