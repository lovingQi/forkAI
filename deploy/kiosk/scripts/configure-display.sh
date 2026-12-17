#!/usr/bin/env bash
# 自动选择最佳显示分辨率（替代 GNOME Mutter 在登录时执行的 modeset）：
# - Xorg 在无合成 WM（如 Openbox）下可能默认落到 800x600@75Hz，导致 1280x720 车载屏黑屏/超频/裁切
# - 支持 /etc/forkai-kiosk/kiosk.env 中的 KIOSK_RESOLUTION=auto|<WxH>|<WxH@Hz>
set -euo pipefail

ENV_FILE="/etc/forkai-kiosk/kiosk.env"
if [ -f "$ENV_FILE" ]; then
  # shellcheck source=/dev/null
  . "$ENV_FILE"
fi

KIOSK_RESOLUTION="${KIOSK_RESOLUTION:-auto}"

UID_NUM="$(id -u)"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/${UID_NUM}}"
export DISPLAY="${DISPLAY:-:0}"

if [ -z "${XAUTHORITY:-}" ]; then
  if [ -f "${XDG_RUNTIME_DIR}/gdm/Xauthority" ]; then
    export XAUTHORITY="${XDG_RUNTIME_DIR}/gdm/Xauthority"
  elif [ -f "${HOME}/.Xauthority" ]; then
    export XAUTHORITY="${HOME}/.Xauthority"
  fi
fi

command -v xrandr >/dev/null 2>&1 || exit 0
command -v python3 >/dev/null 2>&1 || exit 0

python3 - "$KIOSK_RESOLUTION" <<'PY'
import re
import subprocess
import sys

desired = (sys.argv[1] or "auto").strip()
res = subprocess.run(["xrandr", "--query"], capture_output=True, text=True)
if res.returncode != 0:
    sys.exit(0)

outputs = []
cur = None
for line in res.stdout.splitlines():
    m = re.match(r"^(\S+)\s+(connected|disconnected)\b", line)
    if m:
        name, state = m.group(1), m.group(2)
        if state == "connected":
            cur = {"name": name, "modes": [], "current": None}
            outputs.append(cur)
        else:
            cur = None
        continue
    if cur is not None:
        mm = re.match(r"^\s+(\d+)x(\d+)\s+(.+)$", line)
        if not mm:
            continue
        w, h = int(mm.group(1)), int(mm.group(2))
        mode_str = f"{w}x{h}"
        rest = mm.group(3)
        rates = []
        for rm in re.finditer(r"(\d+(?:\.\d+)?)([*+]?[*+]?)", rest):
            rate = float(rm.group(1))
            flags = rm.group(2)
            is_cur = "*" in flags
            is_pref = "+" in flags
            if is_cur:
                cur["current"] = (mode_str, rate)
            rates.append((rate, is_pref, is_cur))
        if rates:
            cur["modes"].append({"mode": mode_str, "w": w, "h": h, "rates": rates})

if not outputs:
    sys.exit(0)

want_mode = None
want_rate = None
if desired and desired.lower() != "auto":
    if "@" in desired:
        want_mode, r_str = desired.split("@", 1)
        try:
            want_rate = float(r_str)
        except ValueError:
            want_rate = None
    else:
        want_mode = desired

for idx, out in enumerate(outputs):
    modes = out["modes"]
    if not modes:
        continue
    chosen = None
    if want_mode:
        for md in modes:
            if md["mode"] == want_mode:
                if want_rate is not None:
                    best_r = min(md["rates"], key=lambda x: abs(x[0] - want_rate))[0]
                else:
                    best_r = min(md["rates"], key=lambda x: abs(x[0] - 60.0))[0]
                chosen = (md["mode"], best_r)
                break
    if chosen is None:
        # 1) 优先 EDID preferred (+)
        for md in modes:
            prefs = [r for r in md["rates"] if r[1]]
            if prefs:
                best_r = min(prefs, key=lambda x: abs(x[0] - 60.0))[0]
                chosen = (md["mode"], best_r)
                break
    if chosen is None:
        # 2) 无 preferred 标记时选最大分辨率，同分辨率优先最接近 60Hz（避免落到 800x600@75Hz）
        best_md = max(modes, key=lambda md: md["w"] * md["h"])
        best_r = min(best_md["rates"], key=lambda x: abs(x[0] - 60.0))[0]
        chosen = (best_md["mode"], best_r)

    target_mode, target_rate = chosen
    cur_sel = out["current"]
    if cur_sel and cur_sel[0] == target_mode and abs(cur_sel[1] - target_rate) < 0.5:
        continue

    cmd = ["xrandr", "--output", out["name"], "--mode", target_mode, "--rate", f"{target_rate:.2f}"]
    if idx == 0:
        cmd.append("--primary")
    print(f"[forkai-display] {out['name']}: {cur_sel} -> {target_mode}@{target_rate:.2f}Hz", flush=True)
    subprocess.run(cmd, check=False)
PY
