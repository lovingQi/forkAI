# forkAI 架构设计 V2

- 版本：V2
- 日期：2026-08-04
- 对应代码状态：services/core Week 1-4 完成（回归全绿）

## 1. 总体架构

```
┌─────────────────────────────┐
│  浏览器前端 apps/web          │
│  （PTT 语音/编辑器/监控）      │
└──────┬──────────────────────┘
       │ HTTP/WS  PCM16
       ▼
┌──────────────────────────────────────────────┐
│  forkai-core（FastAPI，:19000）               │
│  ├─ api/        REST + WS 路由                │
│  ├─ asr/        云端整句识别（SiliconFlow + 可选 Grok2API）│
│  ├─ nlu/        规则快路径（可关）→ 云端 LLM     │
│  ├─ executor    意图执行 + 分级锁定             │
│  ├─ tasks/      参数schema + ParamDialogue    │
│  ├─ taskflow/   任务流引擎（校验/存储/执行/匹配）│
│  ├─ safety/     点动看门狗 + 急停监视          │
│  ├─ session/    配对/现场锁/唤醒武装           │
│  ├─ tts/        缓存 → CosyVoice2/Grok Voice → piper → mock │
│  └─ jarvis/     车端 HTTP 客户端 + route 构造  │
└──────┬───────────────────────┬───────────────┘
       │ HTTP /api/* + WS      │ OpenAI 兼容
       ▼                       ▼
┌──────────────┐      ┌─────────────────┐
│ jarvis 车端   │      │ SiliconFlow /     │
│ （:8080）     │      │ DeepSeek / Grok2API│
└──────────────┘      └─────────────────┘
前端静态托管：core 直接挂载 apps/web/dist（存在时）。
```

## 2. 模块职责表

| 模块 | 文件 | 职责 |
|------|------|------|
| asr.cloud | app/asr/cloud.py | SiliconFlow 整句转写、模型列表、延迟探测；所选 grok-stt 走自建 Grok2API；超时抛 ASRError |
| asr.pcm_wav | app/asr/pcm_wav.py | PCM16 → WAV |
| asr.engine | app/asr/engine.py | SherpaASR 保留未在 PTT 路径加载 |
| asr.stream | app/asr/stream.py | 本地流式封装（PTT 不再使用） |
| asr.capture | app/asr/capture.py | CabinListener 保留但 main 不再启动 |
| nlu.rules | app/nlu/rules.py | 正则意图全表 + 唤醒词同音字模糊匹配 + ASR 纠偏表 |
| nlu.llm | app/nlu/llm.py | 云端 chat/completions（SiliconFlow / 官方 DeepSeek），JSON 校验；失败整句不执行 |
| nlu.router | app/nlu/router.py | STOP 快路径；规则门限（残余/否定）决定是否交 LLM；禁止失败回落规则首命中 |
| nlu.prompts | app/nlu/prompts.py | 闭集理解器 prompt（否定/单位/最多 N 条）+ 意图白名单 |
| executor | app/executor.py | 意图执行：点动/货叉/任务/查询/流控 + 对话整合 + 分级锁定；车端调用后记 ACT |
| tracer | app/tracer.py | 统一追踪：ContextVar 编号、内存环形缓冲、trace/mission 广播。异常自吞，不改变主链路 |
| trace_labels | app/trace_labels.py | 意图与任务流节点的调用式文案、中文标签 |
| trace_observer | app/trace_observer.py | 按配置间隔读 get_state，只记模式/路线/告警/电量档/充电的变化 |
| tasks.schemas | app/tasks/schemas.py | TASK_* 参数 schema（required/safety/default/追问话术/确认策略） |
| tasks.dialogue | app/tasks/dialogue.py | ParamDialogue 追问/确认/取消状态机（30s 惰性超时） |
| tasks.pending | app/tasks/pending.py | 早期挂起存储（已被 dialogue 接管，保留） |
| taskflow.schema | app/taskflow/schema.py | FlowJSON 校验 + 并行组缩点/判环/入口计算 |
| taskflow.store | app/taskflow/store.py | 流程 JSON 持久化 + 中文名索引 |
| taskflow.engine | app/taskflow/engine.py | FlowEngine 状态机/pause/resume/cancel/断网续跑/低电量/快照 |
| taskflow.matcher | app/taskflow/matcher.py | 流程名模糊匹配（编辑距离，阈值 0.6） |

追踪挂在 EventBus 监听器上：`tts`→SAY，`watchdog_stop`/`site_changed`/`flow_charge_full`→GUARD，`wake_armed`→HEAR，`flow_jarvis_lost`/`flow_jarvis_back`→LINK。`trace` 与 `mission` 自身不再入监听，避免回环。语音复合指令在执行前广播完整 mission（步骤先排队），再逐条更新；下发成功记 sent，不记 done。任务流用节点状态同步 mission，低电量自动充电作为 inserted 步骤插入。
| safety.watchdog | app/safety/watchdog.py | 点动看门狗（默认 2s 无指令自动停） |
| safety.alarm_monitor | app/safety/alarm_monitor.py | 急停上升沿强制退出现场锁 |
| jarvis.client | app/jarvis/client.py | 车端 HTTP 客户端（state/map/params/control/start_route） |
| jarvis.routes_builder | app/jarvis/routes_builder.py | 五种任务 route 节点构造，缺参抛 ValueError |
| tts.service | app/tts/service.py | 合成入口：缓存 → 云端 → piper → mock |
| tts.cloud | app/tts/cloud.py | SiliconFlow CosyVoice2 / 自建 Grok Voice 客户端 + WAV 头修正 |
| tts.cache | app/tts/cache.py | 按文本哈希落盘；超限按 mtime 淘汰 |
| tts.prewarm | app/tts/prewarm.py | 启动后台预热固定话术与可枚举参数 |
| tts.piper | app/tts/piper.py | piper CLI 合成（拉丁字母转写）+ mock 回退 |
| session.manager | app/session/manager.py | 配对码/Token/现场锁/唤醒武装（TTL 管理） |
| events | app/events.py | /ws/events 客户端集合 + broadcast |
| api | app/api/*.py | REST/WS 端点（见 api-v2.md） |
| console.store | app/console/store.py | 向导标记、车载屏口令、参数备份与修改日志 |
| console.controller | app/console/controller.py | 按住行驶、避障开关、货叉步进、软件急停 |
| console.params_service | app/console/params_service.py | 参数说明、整段下发、备份恢复 |
| console.net / selfcheck | app/console/net.py、selfcheck.py | 二维码主机地址、开机自检 |

车载屏走 `POST /api/pair/local`（本机回环地址 + kiosk 口令）免码进入。`console.allowLanKiosk` 默认 `false`；为 `true` 时非回环地址凭正确口令也可配对，只用于调试。手机扫描 join-ticket 里的地址，`POST /api/pair/join` 一次完成配对并取得现场锁。遥控、货叉和改参数仍要现场锁；软件急停任意已配对终端都能触发。

V2.2 车载屏界面在 `apps/web/src/hmi`，带 kiosk 口令且向导完成后只走 `/hmi`。设置、密码、话术覆盖、任务记录和临时任务在 `services/core/app/hmi`。任务流增加 `auto_drive` 与 `wait` 两种节点。

## 3. 关键链路时序

### 3.1 文本语音指令（/api/voice/text）

```
前端 → POST /api/voice/text {text,channel}
core → auth(Bearer) → cabin 通道先匹配唤醒词（命中→arm_wake+TTS"在"+广播，纯唤醒词直接返回）
    → correct_asr 纠偏 → router.parse_intent → [意图列表]
    → 逐个 executor.handle（锁定检查/对话/执行）→ render 话术 → TTS（缓存/云端/piper）
    → broadcast intent + tts（每意图一轮）
    → 返回 {succeed,intent,utterance,audioBase64,target,intents[]}
```

### 3.2 WS 音频链路（/ws/audio）

```
前端 → WS 连接 → 首帧 JSON {pairToken,channel}（失败 4401 关闭；channel 忽略，一律 ptt）
     → 二进制帧 PCM16 16kHz mono 缓冲
     → {"event":"end"} → 打成 WAV → 云端 /audio/transcriptions（超时 5s）
     → 空音频/空识别则静默回 final errorCode=asr_empty（不播 fail_asr）
     → 超时/HTTP 失败则播 fail_asr 并回 final errorCode=asr_failed
     → 成功则 broadcast asr_final → run_utterance → 回发 {"type":"final",...}
```

### 3.3 任务流执行链路

```
编辑器/语音 → POST /api/flows/{id}/start（或 FLOW_START 确认后）
engine → 全局互斥检查 → 逐单元执行：
  任务节点 → build_route → start_route（重试3次）→ 每 500ms 轮询 get_state
    → _is_node_done 判完成（超时 node_timeout_s 判 failed）
  drive 节点 → control(drive) → 定时 → control(stop)
  succeeded → success 出边；failed → fail 出边（无则流 failed）
  每次状态变化 broadcast flow_event；暂停/取消即时响应
```

### 3.4 追问确认链路（ParamDialogue）

```
TASK_* 缺 required 参数 → 挂起会话(stage=collect) → 追问第一参
用户回答（任意文本，优先喂对话，UNKNOWN 也消费）→ 提取参数 → 下一问/集齐
集齐 → stage=confirm → "确认执行：{summary}吗"
"确认" → 执行（fork/task 需现场锁；flow 不需要）；"取消" → 放弃
30s 无应答 → 超时清理，晚到确认回 "已超时，任务取消"
```

## 4. route 完成判定语义（真车待校准）

- **唯一判定函数：`FlowEngine._is_node_done(state, route_name)`**（engine.py）。
  当前为 mock 语义：`state.current_routes.routes == route_name and status == "finished"`。
- jarvis 真车 HTTP 映射：`POST /api/control/scheduler` 内联 route（源码已确认：JWebHttpServer.cpp:62 注册 → JWebService::SchedulerThis，JWebService.cpp:786-793）；body 为 `{"name":..., "content":{"a":{cmd,...}}}`（节点表在 content 键下）。备选 `/api/control/routes` 命名路线。真车对接时只改 `_is_node_done` 与 `JarvisClient.start_route` 两处。

## 5. 模型清单

| 模型 | 位置 | 大小 | 实测表现 |
|------|------|------|----------|
| sherpa-onnx-streaming-zipformer-zh-14M-2023-02-23（int8） | services/core/models/asr/ | 78M | RTF≈0.06 @x86 num_threads=1（2线程非确定）；指令词热词加权；"电量"等同音词靠纠偏表 |
| Qwen2-0.5B-Instruct Q4_K_M | services/core/models/llm/ | 380M | 格式守法；复合指令偶有漏意图/单位换算错误；靠白名单校验+规则数值覆盖+部分规则回退兜底；保留升 1.5B 选项 |
| piper zh_CN-huayan-medium | services/core/models/piper/ | 63M | RTF≈0.1；云端不可达时兜底 |
| CosyVoice2-0.5B（SiliconFlow） | 云端 API | — | 非流式短句中位约 700ms；WAV 24kHz；本地缓存命中后零合成延迟 |

llama.cpp 为 b10256 源码编译（-DGGML_NATIVE=OFF -DLLAMA_CURL=OFF，gcc 9.4），二进制在 services/llm-sidecar/bin/。

## 6. 与 TS 旧架构对应关系

| V1（冻结） | V2 |
|------------|-----|
| voice-gateway src/index.ts | app/main.py + app/api/* |
| voice-gateway src/session.ts | app/session/manager.py |
| voice-gateway src/watchdog.ts | app/safety/watchdog.py |
| voice-gateway src/jarvis.ts | app/jarvis/client.py |
| voice-gateway src/executor.ts | app/executor.py |
| voice-gateway src/intent.ts | app/nlu/rules.py |
| voice-gateway src/speak.ts | app/speak.py（渲染/路由）+ app/tts/service.py（合成入口） |
| voice-gateway config/gateway.config.yaml | config/core.config.yaml |
| voice-gateway config/utterances.zh-CN.json | config/utterances.zh-CN.json（扩充） |
| services/speech（TTS HTTP 服务） | app/tts/service.py（云端+缓存）+ app/tts/piper.py（core 内 piper CLI 兜底） |
| packages/shared 类型 | 继续为前端共享类型源（IntentName 同步扩充） |

## 8. 建图服务（V2.1 三期第一阶段）

浏览器只访问 forkai-core。`/api/mapping/*` 和 `/ws/mapping/tasks/{id}/live` 由 core 鉴权后代理到 `127.0.0.1:19010` 的 forkai-mapping。建图服务负责 Foxglove Bridge 接入、每个任务拉起一次 Cartographer 进程、gRPC、实时栅格和地图目录。引擎程序、proto 和 Lua 由感知同事部署，默认路径 `/opt/forkai-engines/mapping-engine-2d`。3D Traverse 与离线、增量不在第一阶段。
