# forkAI 验收清单 V2

- 版本：V2
- 日期：2026-08-04
- 对应代码：services/core Week 1-4 完成（mock 全自动回归通过）

## 1. 验收环境

mock 全自动环境（三服务）：

```bash
node services/mock-jarvis/src/index.js                 # :8080
services/llm-sidecar/run-llama-server.sh               # :19002（复合指令/回归第4项需要）
cd services/core && .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 19000
```

自动回归脚本（services/core 目录下）：

```bash
.venv/bin/python scripts/week2_regression.py     # 闸门A+六任务+语音体验+降级，9 项
.venv/bin/python scripts/week3_engine_test.py    # 任务流引擎 7 项（内嵌 week2 全量）
.venv/bin/python scripts/week4_voice_flow_test.py # 语音触发任务流+异常收尾 9 项
```

最近一次全量结果：week2 9/9 PASS、week3 7/7 PASS、week4 9/9 PASS（2026-08-04/05，x86 开发机）。

## 2. 闸门 A 回归（V1 清单 → V2 脚本断言）

| V1 闸门A 项 | V2 对应断言 |
|-------------|-------------|
| 1 配对 | week2 #1 配对+解锁 |
| 2 现场解锁 | week2 #1（409 自动 force 接管） |
| 3 前进话术 | week2 #2 点动 MOVE_FWD；#6 TTS 音频有效性 |
| 4 看门狗 2s 自动停 | mock 日志 action=stop（week2 #2 后自动发生） |
| 5 调速话术 | week2 前置链路覆盖（speed_set 意图单测 rules） |
| 6 停止 | week2 #7 后"停止"；week3 #6 锁定中停止放行 |
| 7 未解锁拒绝+停止可用 | week4 #7 急停退出后 fail_no_site；week2 全流程 |

## 3. 六任务验收表

| 任务 | 指令示例 | 预期话术 | mock 断言（脚本项） |
|------|----------|----------|---------------------|
| drive 点动 | 前进 | 好的，前进 | week2 #2（drive payload + 2s 看门狗 stop） |
| head 旋转 | 原地转90度 | 好的，原地转90度 | week2 #2（pose[2]/度 变化约 +90°） |
| focklift 货叉 | 升到150毫米 | 好的，货叉调到150毫米 | week2 #2（fork_height==150）；大幅确认流 week2 回归含货叉确认 |
| follow_back 点到点 | 从A点到B点 → 确认 | 确认执行：…吗 → 好的，从…到… | week2 #2（确认流）+ #3（追问流） |
| get_pallet 取货 | 识别栈板 | 好的，开始栈板识别取货 | week2 #2（status=栈板识别取货完成） |
| charge 充电 | 去1号充电桩充电 | 好的，前往1号充电桩充电 | week2 #2（charing=true，stop 复位） |

## 4. 任务流验收（week3/week4 脚本项）

| 场景 | 脚本断言 |
|------|----------|
| 建流/列表/中文名 | week3 #1 建流；week4 #1 两条中文流程 |
| 顺序执行三节点 succeeded | week3 #1（轨迹打印） |
| 节点超时 + fail 分支 | week3 #2（n1 failed → charge succeeded） |
| 暂停/继续（重发当前节点） | week3 #3；week4 #3（语音） |
| 取消（剩余 skipped） | week3 #4 |
| 低电量自动暂停+充电+充满广播 | week3 #5 |
| 断网续跑（lost/back 广播） | week4 #6 |
| 急停强制退出现场 | week4 #7 |
| 快照恢复（重启→paused） | week4 #8 |
| 分级锁定 | week3 #6 / week4 #5 |
| 语音触发（精确/模糊/不存在） | week4 #2/#4 |
| 配对码一次性/现场码轮换 | week4 #9 |

## 5. 性能指标

| 指标 | 目标 | 实测（x86 开发机） |
|------|------|---------------------|
| ASR | RTF<1（延迟<1s） | RTF≈0.06（num_threads=1，14M int8）；RK3588 待复核 |
| LLM 意图抽取 | <3s | 0.5B Q4_K_M 本地 <1s；超时上限 timeout_s=3 可配 |
| TTS | — | piper RTF≈0.1；云端 CosyVoice2 短句中位约 700ms（x86 开发机实测） |
| 任务成功率 | >95% | 试点统计方法：文本日志（保留 7 天）中 intents ok=true 占比，按周统计；mock 环境回归 100% 不构成试点数据 |

## 6. 真车待办清单（人工项）

1. **步骤21（真车 route 语义）**：`POST /api/control/scheduler`（源码已确认映射与 body 结构：name+content 嵌套）真车联调；五种节点（head/focklift/follow_back/get_pallet/charge）参数语义验证；`_is_node_done` 已按源码结论实现复合判定（routes→TEMP_DEFAULT + 任务物理量），真车复核。
2. **步骤50（ASR 真机）**：RK3588 上 sherpa-onnx aarch64 推理 RTF/线程数复核；麦克风采集（cabin_listen.enabled）实测。
3. **步骤51（LLM 真机）**：llama.cpp aarch64 编译（-DGGML_NATIVE=OFF）与 Qwen2-0.5B/1.5B 选型复核。
4. **步骤58（试点部署）**：整车联调、站点名大小写口径确认（当前 norm 小写化）、音区实测唤醒率。
5. 云端 TTS 音色/音量真机听感确认。

## 7. V2.1 控制台验收

软件证据（Mock / 浏览器，不能代替真车）：

- `scripts/console_test.py`：车载屏配对、扫码凭证、现场锁门控、八方向、速度裁剪、关避障、货叉、急停、参数、向导、自检。
- `tests/e2e/specs/07`–`10`：开机与扫码、基本控制、参数、初始向导。
- 协议检查 (e)(f)：`forkextend` route 结构、`POST /api/config` 整段下发。

真车待验（E5，未执行）：

1. 八个方向的 `trans/rot` 符号与平顺性（按住 200ms 重发是否反复重激活 safedrive）。
2. `trans` 速度口径（车端源码有 `speed/100` 换算，mock 把 trans 直接当 mm/s）。
3. 行驶中软件急停关电机是滑行还是制动。
4. 关避障后 core 崩溃，避障要等 core 重启才恢复。
5. R1500 原地转向。
6. 参数整段写入后的热重载效果，尤其激光与避障。

—— 真车联调完成后填 docs/test-report.md（本版不含）。

## 8. V2.2 车载屏验收

软件证据（Mock / 浏览器，不能代替真车或实屏）：

- `scripts/flow_nodes_test.py` 7/7：前往点位到位、不存在的点失败、停留 2 秒、一直等待后继续。
- `scripts/protocol_conformance.py` 11/11：含 `auto_drive`、`wait` 路线体。
- `scripts/hmi_api_test.py` 14/14：设置、密码锁定、话术覆盖、临时任务和记录。
- `tests/e2e/specs/13`–`18`：外壳、急停横幅、待机、任务、语音和手动操作、设置、地图编辑缩放。用例 18 的在线建图取决于建图服务是否带引擎。
- 2026-11-16 开发机：上述脚本与用例 13–17 通过；用例 18 在无在线引擎的 19010 上只验证了地图编辑缩放。用例 3 文本指令未通过。独立部门评审未形成。

真车与实屏待验（E5/E6，未执行）：

1. `auto_drive` 到位判定是否与车端 pose、地图点坐标一致。
2. `stop` 结束一直等待后，车端路线是否回到空闲。
3. 物理急停是否表现为 `alarm=estop`，横幅是否出现。
4. 10 寸触屏上的按钮、双指缩放和长按。
5. RK3588 上待机眼睛动画和建图三维的帧率。
