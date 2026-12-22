#!/usr/bin/env bash
# 车载屏全屏 Kiosk 启动器：
# 1. 等待 forkai-core 健康就绪与窗口管理器就绪
# 2. 动态通过受限 helper 读取 kiosk.token（不硬编码口令）
# 3. 再次确认科大讯飞麦克风为默认输入源
# 4. 以全屏免弹窗 Kiosk 模式启动原生 Firefox（兼容 Chromium）
set -euo pipefail

ENV_FILE="/etc/forkai-kiosk/kiosk.env"
if [ -f "$ENV_FILE" ]; then
  # shellcheck source=/dev/null
  . "$ENV_FILE"
fi

FORKAI_PORT="${FORKAI_PORT:-19000}"
KIOSK_BROWSER="${KIOSK_BROWSER:-auto}"
HEALTH_URL="http://127.0.0.1:${FORKAI_PORT}/api/health"
TOKEN_HELPER="/usr/local/bin/forkai-read-kiosk-token"
MIC_SCRIPT="/usr/local/lib/forkai-kiosk/select-kiosk-mic.sh"
DATA_DIR="${HOME}/.local/share/forkai-kiosk"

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

log() { echo "[forkai-kiosk] $*"; }

# 1. 等待 X11 与窗口管理器就绪（确保 _NET_WM_STATE_FULLSCREEN 生效）
for _ in $(seq 1 30); do
  if [ -S /tmp/.X11-unix/X0 ]; then
    if command -v xprop >/dev/null 2>&1; then
      if xprop -root _NET_SUPPORTING_WM_CHECK >/dev/null 2>&1; then
        break
      fi
    else
      break
    fi
  fi
  sleep 1
done

# 确认屏幕分辨率为最佳模式（防止热插拔或重启服务后停在 800x600@75Hz）
if [ -x /usr/local/lib/forkai-kiosk/configure-display.sh ]; then
  /usr/local/lib/forkai-kiosk/configure-display.sh || true
fi

# 关闭 X11 屏保与 DPMS 息屏
if command -v xset >/dev/null 2>&1; then
  xset s off -dpms s noblank 2>/dev/null || true
fi

# 2. 等待 forkai-core 就绪
log "等待后端就绪: ${HEALTH_URL}"
READY=0
for _ in $(seq 1 90); do
  if curl -sf -m 2 "$HEALTH_URL" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 1
done
if [ "$READY" != 1 ]; then
  log "后端在 90s 内未就绪，退出以便 systemd 重试"
  exit 1
fi

# 3. 动态读取 kiosk.token
TOKEN=""
for _ in $(seq 1 30); do
  if TOKEN="$(sudo -n "$TOKEN_HELPER" 2>/dev/null)" && [ -n "$TOKEN" ]; then
    break
  fi
  sleep 1
done
if [ -z "$TOKEN" ]; then
  log "无法读取 kiosk.token（检查 ${TOKEN_HELPER} 与 sudoers 配置）"
  exit 1
fi

KIOSK_URL="http://127.0.0.1:${FORKAI_PORT}/?kiosk=${TOKEN}"

# 4. 启动浏览器前再次确保科大讯飞麦克风为默认输入源
if [ -x "$MIC_SCRIPT" ]; then
  "$MIC_SCRIPT" --wait 5 || true
fi

# 判断可用原生浏览器（跳过 Ubuntu 20.04 的 snap 占位脚本）
find_native_chromium() {
  local cand
  for cand in chromium google-chrome google-chrome-stable chromium-browser; do
    local bin
    bin="$(command -v "$cand" 2>/dev/null || true)"
    [ -n "$bin" ] || continue
    # 若是 snap 包装脚本则跳过
    if head -c 512 "$bin" 2>/dev/null | grep -q 'snap run'; then
      continue
    fi
    echo "$bin"
    return 0
  done
  return 1
}

find_firefox() {
  command -v firefox 2>/dev/null || return 1
}

BROWSER_KIND=""
BROWSER_BIN=""

case "$KIOSK_BROWSER" in
  firefox)
    BROWSER_BIN="$(find_firefox || true)"
    BROWSER_KIND="firefox"
    ;;
  chromium)
    BROWSER_BIN="$(find_native_chromium || true)"
    BROWSER_KIND="chromium"
    ;;
  auto|*)
    # 默认优先原生 Firefox（Ubuntu 20.04 arm64 自带原生 deb），无 Firefox 时回退原生 Chromium
    if BROWSER_BIN="$(find_firefox || true)" && [ -n "$BROWSER_BIN" ]; then
      BROWSER_KIND="firefox"
    elif BROWSER_BIN="$(find_native_chromium || true)" && [ -n "$BROWSER_BIN" ]; then
      BROWSER_KIND="chromium"
    fi
    ;;
esac

if [ -z "$BROWSER_BIN" ]; then
  log "未找到可用的浏览器（KIOSK_BROWSER=${KIOSK_BROWSER}）"
  exit 1
fi

mkdir -p "$DATA_DIR"

if [ "$BROWSER_KIND" = "firefox" ]; then
  PROFILE_DIR="${DATA_DIR}/firefox-profile"
  mkdir -p "$PROFILE_DIR"

  # 每次启动写入干净的 Kiosk 策略：免麦克风授权弹窗、允许自动播报 TTS、禁崩溃恢复与各类弹窗
  cat > "${PROFILE_DIR}/user.js" <<'EOF'
// forkAI Kiosk 自动生成，请勿手工修改
user_pref("media.navigator.permission.disabled", true);
user_pref("media.autoplay.default", 0);
user_pref("media.autoplay.blocking_policy", 0);
user_pref("privacy.webrtc.legacyGlobalIndicator", false);
user_pref("privacy.webrtc.hideGlobalIndicator", true);
user_pref("dom.webnotifications.enabled", false);

user_pref("browser.sessionstore.resume_from_crash", false);
user_pref("browser.sessionstore.max_resumed_crashes", 0);
user_pref("toolkit.startup.max_resumed_crashes", -1);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.startup.homepage_override.mstone", "ignore");
user_pref("browser.aboutwelcome.enabled", false);
user_pref("trailhead.firstrun.didSeeAboutWelcome", true);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("datareporting.healthreport.uploadEnabled", false);
user_pref("toolkit.telemetry.enabled", false);
user_pref("toolkit.telemetry.unified", false);
user_pref("toolkit.telemetry.archive.enabled", false);
user_pref("toolkit.telemetry.reportingpolicy.firstRun", false);
user_pref("app.shield.optoutstudies.enabled", false);
user_pref("browser.ping-centre.telemetry", false);
user_pref("browser.newtabpage.activity-stream.feeds.telemetry", false);
user_pref("browser.newtabpage.activity-stream.telemetry", false);
user_pref("browser.safebrowsing.malware.enabled", false);
user_pref("browser.safebrowsing.phishing.enabled", false);
user_pref("browser.safebrowsing.downloads.enabled", false);
user_pref("network.prefetch-next", false);
user_pref("network.dns.disablePrefetch", true);
user_pref("general.smoothScroll", false);
user_pref("toolkit.cosmeticAnimations.enabled", false);
user_pref("gfx.webrender.software", true);
user_pref("gfx.webrender.software.opengl", false);
user_pref("layout.frame_rate", 30);
user_pref("dom.ipc.processCount", 1);
user_pref("signon.rememberSignons", false);
user_pref("signon.autofillForms", false);
user_pref("extensions.pocket.enabled", false);
user_pref("browser.tabs.warnOnClose", false);
user_pref("browser.warnOnQuit", false);
user_pref("app.update.auto", false);
user_pref("browser.gesture.swipe.left", "");
user_pref("browser.gesture.swipe.right", "");
// 启用触屏友好滚动条（关闭细条自动隐藏并加宽）与禁用软渲染过滚弹性
user_pref("widget.gtk.overlay-scrollbars.enabled", false);
user_pref("widget.non-native-theme.scrollbar.size.override", 16);
user_pref("apz.overscroll.enabled", false);
user_pref("apz.allow_zooming", false);
EOF

  # 仅在没有占用该 profile 的 firefox 进程时清理残留锁文件
  if ! pgrep -u "$UID_NUM" -f "firefox.*${PROFILE_DIR}" >/dev/null 2>&1; then
    rm -f "${PROFILE_DIR}/lock" "${PROFILE_DIR}/.parentlock"
  fi

  # X11 下显式启用 XInput2，使触摸屏手指拖动触发原生页面滚动而非鼠标拖选
  export MOZ_USE_XINPUT2=1
  log "使用 Firefox Kiosk 启动车载屏（profile=${PROFILE_DIR}，MOZ_USE_XINPUT2=1）"
  exec "$BROWSER_BIN" --no-remote --profile "$PROFILE_DIR" --kiosk "$KIOSK_URL"
else
  PROFILE_DIR="${DATA_DIR}/chromium-profile"
  mkdir -p "$PROFILE_DIR"
  log "使用 Chromium Kiosk 启动车载屏（profile=${PROFILE_DIR}）"
  exec "$BROWSER_BIN" \
    --user-data-dir="$PROFILE_DIR" \
    --kiosk \
    --touch-events=enabled \
    --noerrdialogs \
    --disable-infobars \
    --no-first-run \
    --disable-session-crashed-bubble \
    --disable-features=TranslateUI \
    --autoplay-policy=no-user-gesture-required \
    --use-fake-ui-for-media-stream \
    --password-store=basic \
    "$KIOSK_URL"
fi
