# forkAI E2E 测试（Playwright）

浏览器端端到端测试，覆盖配对/解锁/语音/任务流编辑器/急停。

## 运行

```bash
# 1. 构建前端（core 静态托管 dist）
npm run build -w @forkai/web

# 2. 启动 mock + core
node services/mock-jarvis/src/index.js &
cd services/core && ./.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 19000 &

# 3. 跑测试（需 Node 20，用项目内 .node20）
export PATH="$PWD/../../.node20/bin:$PATH"   # 若已在 tests/e2e 则调整
cd tests/e2e
npx playwright test
```

## 用例

| 文件 | 内容 |
|------|------|
| 01-pair | 配对流程（UI 全流程） |
| 02-site | 现场解锁（含 409 抢占确认） |
| 03-voice-text | 文本指令链路（前进/停止话术） |
| 04-ptt-audio | PTT 音频链路（假麦，验证链路走通+优雅降级） |
| 05-flow-editor | 任务流编辑器（加节点/填参/连线/保存/执行/暂停/继续/取消/刷新还原） |
| 06-estop | 急停强制退出现场 |
| 07-boot-join | 车载屏开机、二维码接入 |
| 08-control | 基本控制按住前进与软件急停 |
| 09-params | 参数修改与备份 |
| 10-setup-wizard | 初始向导，完成后进入车载屏首页 |
| 11-mapping | 2D 在线建图入口与现场锁 |
| 12-mapping-3d | 3D 在线建图到保存 |
| 13-hmi-shell | 车载屏外壳与急停横幅 |
| 14-hmi-idle | 待机眨眼，按住不退出，轻触退出 |
| 15-hmi-tasks | 快速下发与自定义任务 |
| 16-hmi-voice-manual | 语音浮层与手动操作 |
| 17-hmi-settings | 主题、密码、播报语 |
| 18-hmi-mapping | 车载屏地图编辑缩放；在线建图仅在引擎可用时执行 |

## 说明

- 假麦（`--use-fake-device-for-media-stream`）提供静音正弦波，ASR 识别为空——用例4 验证链路连通与优雅降级，不验证识别准确率（识别准确率由 services/core/scripts/asr_offline_test.py 与噪声测试覆盖）。
- 失败截图存 `test-results/`。
- 用例5 会创建"E2E演示流程"，测试开头自动清理同名历史流程。
