# 车载屏开机自启方案（Kiosk + 讯飞麦克风 + VNC）

本目录用于将车载工控机（Ubuntu 20.04 GNOME/GDM3 + X11）一键配置为：

1. **开机免密自动登录**桌面用户（固定 X11 `:0`），并禁用息屏、锁屏与休眠；
2. **自动锁定科大讯飞 USB 麦克风**为 PulseAudio 默认输入源（支持开机与热插拔自动恢复），并取消静音；
3. **Vino VNC 开机常驻**（默认监听全部网卡 `:5900`，免本机确认弹窗，默认密码 `133233`）；
4. **车载屏全屏 Kiosk 自动启动与保活**：等待 `forkai-core` `:19000/api/health` 就绪 → 通过受限只读 helper 动态读取 `kiosk.token` → 全屏打开车载屏（默认优先原生 Firefox `--kiosk`，启用 `MOZ_USE_XINPUT2=1` 触控滚动、触屏加宽滚动条、免麦克风授权弹窗、允许 TTS 自动播放、禁崩溃恢复弹窗；同时兼容原生 Chromium `--touch-events=enabled`）。

## 一键安装（新车复用）

在车上仓库目录执行：

```bash
sudo bash deploy/kiosk/install-kiosk.sh
sudo reboot
```

支持通过环境变量覆盖默认配置：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `KIOSK_USER` | `$SUDO_USER`（回退 `ucore`） | 自动登录的桌面用户名 |
| `FORKAI_DIR` | 脚本所在仓库根目录 | forkAI 部署目录（读取 `services/core/data/console/kiosk.token`） |
| `FORKAI_PORT` | `19000` | `forkai-core` 监听端口 |
| `VNC_PASSWORD` | `133233` | VNC 登录密码（1~8 位） |
| `VNC_INTERFACE` | 空（全部网卡） | 指定网卡名则仅监听该网卡，留空监听全部网卡 |
| `KIOSK_BROWSER` | `auto` | `auto`（优先原生 Firefox，其次原生 Chromium）\| `firefox` \| `chromium` |
| `KIOSK_SESSION` | `openbox` | `openbox`（默认，安装轻量无合成 X11 会话替代 `gnome-shell`，消除无 GPU 车机 `llvmpipe` 软渲染 120%+ CPU 占用；若离线无法安装则自动回退 `gnome`）\| `gnome`（沿用原 GNOME 桌面） |
| `KIOSK_RESOLUTION` | `auto` | `auto`（启动前自动通过 `xrandr` 选 EDID 首选或最大分辨率 60Hz，避免无 GNOME 时落到 `800x600@75Hz` 导致屏显异常）\| `1280x720` \| `1280x720@60` |
| `MIC_PATTERN` | `AIUI-USB-MC\|XF_AIUI\|usb-XF_\|iFLYTEK` | PulseAudio 输入源匹配正则（忽略 `.monitor`） |
| `SPEAKER_VOLUME` | `80%` | 开机自动设置的默认扬声器音量（留空则不调整） |
| `JARVIS_VOLUME` | `50%` | 单独为 `jarvis-g` 应用音频流设置的 PulseAudio 音量（留空则不调整），用于平衡车端提示音与车载屏 TTS 响度 |
| `SHARE_ALSA_PULSE` | `1` | 将 `/etc/asound.conf` 改为经由 PulseAudio 混音（备份原文件为 `.forkai.bak`），并为 `urobot.service` 注入 PulseAudio 会话环境，避免 `jarvis-g` 独占 `hw:0` 阻塞浏览器录音与 TTS |

> 安装脚本会将运行时文件复制到 `/usr/local/lib/forkai-kiosk/` 与 `/usr/local/bin/forkai-read-kiosk-token`，独立于仓库工作区；后续仓库 `git pull` 或临时回滚不会破坏系统级自启配置。

## 日常运维与现场调试

SSH 登录后可直接管理用户级服务（先导出当前用户总线）：

```bash
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export DBUS_SESSION_BUS_ADDRESS="unix:path=${XDG_RUNTIME_DIR}/bus"

# 查看状态
systemctl --user status forkai-kiosk forkai-vnc forkai-mic --no-pager

# 查看日志
journalctl --user -u forkai-kiosk -n 50 --no-pager
journalctl --user -u forkai-vnc -n 50 --no-pager

# 现场调试需要临时关闭全屏车载屏
systemctl --user stop forkai-kiosk

# 恢复全屏车载屏
systemctl --user start forkai-kiosk
```

## 一键卸载 / 回滚

```bash
sudo bash deploy/kiosk/install-kiosk.sh --uninstall
sudo reboot
```

卸载会停用用户服务、删除 `/usr/local/lib/forkai-kiosk/`、`/usr/share/xsessions/forkai-kiosk.desktop`、sudoers、udev 规则及 autostart，并从备份还原 GDM3、AccountsService 与 ALSA 配置。
