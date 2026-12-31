# forkAI API 文档 V2

- 版本：V2
- 日期：2026-08-04
- 对应代码：services/core（app/api/*.py、app/main.py）
- 约定：除标注外全部端点需 `Authorization: Bearer {pairToken}`；未配对返回 `401 {"succeed":false,"error":"unpaired"}`。字段名 camelCase，与前端 apps/web 直接对接。

## 1. REST 端点

### 1.1 健康与配对（无需 auth）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/health | `{"ok":true,"vehicleId":"fork-01","watchdogMs":2000}` |
| POST | /api/pair/start | 生成一次性配对码（TTL 5min）→ `{"code":"469628","expiresAt":...}` |
| GET | /api/pair/pending | 当前待确认配对码或 `{"code":null,"expiresAt":0}` |
| POST | /api/pair/confirm | body `{"code":"..."}` → `{"succeed":true,"pairToken","expiresAt","clientId","vehicleId"}`；错误 `400 {"succeed":false,"error":"invalid_code"}` |

### 1.2 现场锁

| 方法 | 路径 | 请求体 | 响应/错误 |
|------|------|--------|-----------|
| GET | /api/site | — | `{"vehicleId","nonce","code","session":null\|{siteSessionId,holderClientId,expiresAt}}` |
| POST | /api/site/unlock | `{nonce?\|code?,force?}` | 成功 `{"succeed":true,"siteSessionId","expiresAt","holderClientId"}`（广播 site_changed）；`409 {"succeed":false,"error":"held","holderClientId"}`；`400 {"succeed":false,"error":"invalid"}` |
| POST | /api/site/end | `{force?}` | `{"succeed":true}`（广播 site_changed holderClientId:null）；`403 not_holder` |

### 1.3 语音

| 方法 | 路径 | 请求体 | 响应 |
|------|------|--------|------|
| POST | /api/voice/text | `{"text":"前进","channel":"ptt"\|"cabin"}` | `{"succeed":true,"intent":{name,slots,rawText},"utterance":"好的，前进","audioBase64":"...","ttsEngine":"cloud-cache","target":"both","intents":[...]}`；空文本 `400 {"succeed":false,"error":"empty"}` |
| POST | /api/voice/stop | — | 等价于以 ptt 通道执行"停止" |
| GET | /api/voice/providers | `?probe=1` 打开下拉时测 ASR/LLM 延迟 | `{"asr":{...},"tts":{...},"ttsVoice":{...},"llm":{...},"nluRulesEnabled","nluMaxIntents","llmThinkingEnabled"}` |
| PUT | /api/voice/providers | `{asrModel?,ttsModel?,ttsVoice?,llmModel?,nluRulesEnabled?,nluMaxIntents?,llmThinkingEnabled?}` | 写入 `runtime_models.yaml`；`nluMaxIntents` 夹紧 1～8 |
| GET | /api/voice/tts-cache | — | `{files,bytes,model,voice,prewarm:{running,total,hit,synthesized,failed}}` |
| POST | /api/voice/tts-cache/clear | — | 停止预热并删除全部 TTS WAV 缓存 |
| POST | /api/voice/tts-cache/prewarm | — | 按当前 TTS 模型/音色后台预热；已在跑则 `409 prewarm_running` |

响应说明：`errorCode`/`audioBase64` 为空时省略该键；`intents` 为完整意图数组（复合指令多元素）；追问/待确认时 `utterance` 为追问或确认话术（如 `请告诉我起点`、`确认执行任务流取货演示流程吗`）。

### 1.4 车端代理

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/state /api/map /api/params | 透传 jarvis；失败 `502 {"error":...}` |
| POST | /api/control/{action} | `drive` 需持现场锁（`403 no_site`）；`stop` 走 watchdog；其余透传 jarvis.control |

### 1.5 任务流

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/flows | `{"flows":[{"id","name","nodes","meta","updatedTs"}]}`。`meta.hidden` 的临时任务不列出 |
| POST | /api/flows | 创建，body=FlowJSON；校验失败 `400 {"succeed":false,"errors":[...]}`；成功 `{"succeed":true,"id"}` |
| GET/PUT/DELETE | /api/flows/{id} | 详情/更新（PUT 同样校验）/删除；不存在 `404 {"succeed":false,"error":"not_found"}` |
| POST | /api/flows/{id}/start | 启动（**不要求现场锁**，任务流与点动分级）；占用 `409 {"succeed":false,"error":"already_running","flowId"}` |
| POST | /api/flow-engine/pause | 暂停（立即停车）；非 running `409 not_running` |
| POST | /api/flow-engine/resume | 继续（当前节点从头重发）；非 paused `409 not_paused` |
| POST | /api/flow-engine/cancel | 取消（停车，剩余节点 skipped） |
| POST | /api/flow-engine/proceed | 结束当前 `wait` 节点（向车端发 stop）。不是等待节点时 `409 not_waiting` |
| POST | /api/flow-engine/ack-failure | 操作员确认已知晓最近一次任务失败（置 `failureAcked=true` 并广播 `flow_failure_acked`；保留 `lastFailure` 供诊断页与故障抽屉查看，语音问询在确认后不再重复播报已消除的旧失败） |
| GET | /api/flow-engine/status | `{"flowId","flowName","flowStatus","currentNodeId","nodeStates":{...},"lastFailure":null\|{code,title,category,severity,detail,suggestion,source,ts,flowId,flowName,nodeId,nodeLabel,occurredAt},"failureAcked":bool}`；flowStatus ∈ idle/running/paused/succeeded/failed/cancelled；nodeStates ∈ pending/running/paused/succeeded/failed/skipped |
| GET | /api/hmi/fault-catalog | `{"catalog":{code:{title,category,severity,suggestion,screenText?}}}`；统一中文错误码知识库（对齐《自研叉车实施文档》§6.1、`ucore` 底层故障与 `FORKAI_*` 任务引擎码） |
| GET | /api/tasks/schemas | 节点参数元信息（按 route cmd 建键，含 auto_drive、wait，见 §3） |
| GET | /api/trace | `?limit=`（默认 300，夹在 1～缓冲容量）。`{"entries":[...],"mission":null\|{...}}`。entries 为最近追踪日志，mission 为当前任务时间线。只读内存，不落盘 |

| GET | /api/console/status | 返回控制台状态（急停锁存、避障开关、速度/货叉限值，并附只读 `directDriver` ROS 底层驱动直连快照） |
| GET | /api/console/driver-status | 返回只读 ROS 底层驱动直连快照（`connected`, `system_status`, `system_error_code`, `battery`, `fault_system`, `fault_driver`, `active_faults`, `ts`），不依赖 `jarvis-g` |
| GET | /api/console/pallet-camera/status | 返回调试屏栈板识别第一视角相机状态（`backend`, `available`, `streaming`, `mode`, `topic`, `hasFrame`, `width`, `height`, `fps`, `previewEnabled`, `palletTaskActive`, `calibration`；其中 `calibration` 按 ROS 标定话题 `/pallet_calibration_topic` > ROS 参数 `/pallet_process_node/*` > `camera-pallet.json` 读取内外参及 `forkSpacingMm`，缺失时为 `null`） |
| POST | /api/console/pallet-camera/enable | `{enable: bool}`，需本机或现场锁（否则 `403 no_site`）；空闲态显式调用 `/vzense_camera_node/enable`（或开发机模拟预览）；栈板识别任务运行中严格拒绝 `409 pallet_task_active` 防止与 `/pallet_camera_node` 冲突 |

### 1.6 mock 调试（仅 services/mock-jarvis）

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | /api/debug/state | `{battery?,score?,vel?,steer_angle?,wheel_speed?,omitSteer?,alarm?,truck_state?,omitTruckState?,charing?,active_faults?,task_error?,omitFaults?,clearFaults?,pallet_detect?,omitPalletDetect?}` 直改内存状态（低电量/定位分/车速舵轮/四向避障/故障码/急停/栈板识别等联调用，非生产端点） |

## 2. WebSocket

### 2.1 /ws/audio（语音音频上行）

1. 连接后**第一条**为 JSON：`{"pairToken":"...","channel":"ptt"}`；校验失败以 code 4401 关闭。`channel` 忽略，一律按 ptt。
2. 之后二进制帧 = PCM16 16kHz mono 音频块，服务端缓冲。
3. 下行 JSON 帧：
   - `{"type":"final","text":"前进","succeed":true,"intent":{...},"utterance":"...","audioBase64":"...","ttsEngine":"...","target":"...","intents":[...]}`（与 /api/voice/text 响应同构）
   - 识别失败：`{"type":"final","text":"","succeed":false,"errorCode":"asr_failed","utterance":"失败：识别失败",...}`
   - 空语音：`{"type":"final","text":"","succeed":false,"errorCode":"asr_empty"}`（不播报、不执行）
4. 文本帧 `{"event":"end"}` = PTT 松开 → 整句上传云端 ASR（超时 5s）→ final。

### 2.2 /ws/events（事件广播）

连接后可发 `{"type":"auth","pairToken":"..."}` 绑定 clientId（可选）。消息格式 `{"type","payload","ts"}`。事件类型全枚举：

| type | payload | 时机 |
|------|---------|------|
| tts | `{text,style,target,audioBase64,ttsEngine,clientId}` | 每次话术播报（含唤醒应答/低电量/急停） |
| intent | `{clientId,channel,intent,ok,errorCode,utterance}` | 每个意图执行后 |
| site_changed | `{holderClientId,expiresAt,stolen}` 或 `{holderClientId:null,reason?}` | 解锁/结束/急停强制退出 |
| watchdog_stop | `{}` | 看门狗超时自动停车 |
| wake_armed | `{clientId,until}` | 唤醒武装/滚动续期 |
| asr_final | `{clientId,channel,text}` | ASR 出 final（TTS 打断信号） |
| flow_event | `{flowId,flowName,nodeId,nodeStatus,flowStatus,failure?}` | 任务流每次节点/流状态变化；节点或流失败时携带结构化 `failure`（码/标题/排查建议/失败步骤） |
| flow_failure_acked | `{flowId,occurredAt}` | 操作员确认最近一次任务失败（同步关闭多端留屏卡） |
| flow_jarvis_lost | `{flowId,failures}` | 断网轮询失败（每 2s） |
| flow_jarvis_back | `{flowId}` | 断网恢复（节点重发） |
| flow_charge_full | `{flowId,battery}` | 低电量充电至恢复阈值 |
| trace | `{id,ts,traceId,cat,msg,status,durMs,data}` | 一条推理日志。cat ∈ HEAR/NLU/PLAN/ASK/GUARD/ACT/TASK/OBS/SAY/LINK；status ∈ info/running/ok/warn/fail。data.metric 可选 `{kind,model?,engine?,ms?,ok,where}`，where ∈ cloud/local/browser |
| mission | `{traceId,source,title,status,startedTs,endedTs,steps}` | 当前任务整包。source ∈ voice/flow；status ∈ running/waiting/paused/succeeded/failed/cancelled。steps[] = `{id,call,label,status,inserted,note}`，步骤 status ∈ queued/running/waiting/sent/done/failed/skipped/paused。任务流 running/paused 时，语音任务不覆盖它 |

刷新页面或事件通道重连后，用 `GET /api/trace` 补拉。缓冲默认 500 条（`config trace.capacity`），只在内存，core 重启清空。车况差量观察默认 1 秒（`trace.observe_poll_ms`，0 为关闭）。

### 2.3 /ws/high、/ws/low

透传代理 jarvis `ws://{jarvis}/ws/high|low`：仅把下行数据转发给客户端；任一侧关闭则两侧关闭。对于叉车车型（`robot_type` 含 `flt`），`/ws/high` 与 `GET /api/state` 额外透出只读舵轮遥测 `steer_angle`（单位 `°`，左正右负，源自 `jodom_flt.wheel_angle`）与 `wheel_speed`（单位 `mm/s`，源自 `jodom_flt.wheel_speed * 1000`）；未收到 `jodom_flt` 或老车端缺省时省略两字段。执行过栈板识别任务（`get_pallet` / 带相机 `follow_back`）后，`/ws/high` 与 `GET /api/state` 透出只读 `pallet_detect`（含 `version`、`active`、`source`、`stage`、`frame="map"`、`source_frame="odom"|"map"`、`filtered`、`sample_count`/`need_frames`、`pallet_width`/`pallet_length`、融合后前沿面中心位姿 `pose`、最新单帧原始观测 `raw_pose`/`raw_local`、最近原始样本 `raw_samples` 与控制器跟踪参考线 `ref_line`；任务结束后保留最近一次观测，老车端缺省时省略）。

### 2.4 /ws/console/pallet-camera（调试屏栈板第一视角）

按需懒启动（无客户端连接时零订阅、零 CPU/带宽开销）。连接后 5 秒内首帧须发 `{"type":"auth","pairToken":"...","mode":"rgb"|"depth"|"detect"}` 鉴权（失败关闭码 `4401`）；运行中客户端可发 `{"type":"mode","mode":"rgb"|"depth"|"detect"}` 在彩色、深度伪彩与 `pallet_process_node` 带红框 YOLO 检测图之间切换。服务端下发文本 JSON 状态帧（`{"type":"status",...}`，含相机标定内外参 `calibration`）与二进制图像帧 `[u32 大端头长度][UTF-8 头 JSON][JPEG/PNG 字节]`。真车环境 `rgb`/`depth` 通过系统 Python + ROS Noetic 只读订阅 `/vzense_camera_node/{rgb,depth}/image_raw`，`detect` 通过监听 `/usr/local/urobot/logs/pallet_camera_logs/detect/*_rknn.jpg`（校验完整 JPEG 头尾）实现任务中实时推流及任务后保留末帧复盘；无 ROS 的开发机自动降级为同步 `pallet_detect` 的模拟第一视角帧。

## 3. FlowJSON Schema

```json
{
  "id": "（服务端生成或自带）",
  "name": "取货演示流程",
  "nodes": [{"id": "n1", "type": "focklift", "params": {"pos": 150}}],
  "edges": [{"from": "n1", "to": "n2", "on": "success"}],
  "parallel_groups": [["n3", "n4"]],
  "options": {"node_timeout_s": 120},
  "ui": {"positions": {"n1": {"x": 80, "y": 120}}, "viewport": {}}
}
```

- `type` ∈ focklift / head / follow_back / get_pallet / charge / drive / auto_drive / wait。
- 可选 `meta`：车载屏任务为 `{source:"hmi",version:1,kind,steps,loops,endAction,createdTs}`。引擎不读取。后台编辑器保存时不保留 `meta`。`meta.hidden` 的任务不出现在列表。
- validate 规则（POST/PUT 时执行，400 返回 errors 数组）：节点类型合法；required 参数齐（复用 §4 schema，focklift 需 pos、drive 需 duration_s）；边 from/to 引用存在；`on` ∈ success|fail；每节点每类出边 ≤1 条；并行组引用存在且不重叠；入口节点（无入边，并行组视作整体）恰好 1 个；无环（缩点 DFS）。
- `options.node_timeout_s`（流级）、节点 `params.timeout_s`（节点级）可覆盖 config `taskflow.node_timeout_s`。
- `ui` 为前端布局扩展字段，后端不解析、原样存取。

## 4. 六任务参数表（GET /api/tasks/schemas 同源）

| 节点 | 参数 | 类型 | required | safety | default | 追问话术 |
|------|------|------|----------|--------|---------|----------|
| head | angle | number | ✓ | ✓ | — | 请告诉我旋转角度，多少度 |
| head | speed | number | | | 30 | |
| focklift | pos | number | ✓ | ✓ | — | 请告诉我目标叉高（毫米） |
| focklift | wait / tolerance | number | | | 20 / 20 | |
| follow_back | start_name | name | ✓ | ✓ | — | 请告诉我起点 |
| follow_back | target_name | name | ✓ | ✓ | — | 请告诉我终点 |
| follow_back | get_pallet | bool | | | false | |
| get_pallet | lift_height | number | | ✓ | 90 | （全默认不追问） |
| get_pallet | 其余 10 项 | number/bool | | | 见 schema | |
| charge | goal | name | | | "auto" | （不追问） |
| charge | side / angle / waitTime | number | | | 0 / 5 / 10 | |
| drive | duration_s | number | ✓ | | — | 请告诉我点动时长（秒） |
| drive | trans / rot / speed | number | | | 500 / 0 / 50 | |

确认策略：follow_back 参数齐后必须汇总确认（confirm=True）；head/get_pallet/charge 参数齐直接执行；货叉语音意图 |目标-当前| > confirm_threshold(100mm 可配) 时需确认。

## 5. 意图全表（app/nlu/rules.py）

| 意图 | 触发词示例 | 动作 |
|------|-----------|------|
| CONFIRM | 确认/是的/好/执行/对的 | 对话确认执行 |
| CANCEL | 取消/算了/不用了/停止确认 | 对话放弃 |
| FLOW_START | 执行/开始/运行 + 流程名 | 任务流匹配→确认→启动 |
| FLOW_PAUSE/RESUME/CANCEL | 暂停任务/继续任务/取消任务 | 流控 |
| STOP | 停止/停下/停车/急停/停 | watchdog.stop + 清唤醒武装 |
| MOVE_FWD/MOVE_BACK | 前进/往前/走吧；后退/往后/倒车 | 点动（看门狗） |
| TURN_LEFT/TURN_RIGHT | 左转/往左；右转/往右 | 点动转向 |
| TASK_HEAD | 原地转90度/左转45度/掉头 | head route（掉头=180°） |
| FORK_LIFT_UP/DOWN | 升起货叉/升一点；放下货叉/降一点 | 货叉至 max/min |
| FORK_LIFT_TO | 升到150毫米/升到1.5米/货叉调到210 | 货叉至指定高度（单位换算 mm） |
| SPEED_UP/DOWN/SET | 快点/加速；慢点/减速；速度调到500 / 1000 | 调 trans 幅度（step～max mm/s） |
| IDLE / DOCK | 空闲/待机；回充/去充电 | control idle / dock |
| GOTO_GOAL | 去A区/前往B点 | control goto |
| TASK_FOLLOW_BACK | 从A点到B点/从A去B/盲叉取货 | follow_back route（盲叉→get_pallet=true） |
| TASK_GET_PALLET | 识别栈板/相机取货/自动取货 | get_pallet route |
| TASK_CHARGE | 去1号充电桩充电/去2号充电 | charge route |
| QUERY_BATTERY/MODE/POSE | 电量多少/什么模式/位置在哪 | get_state 查询 |
| QUERY_FORK_HEIGHT/MOTOR | 叉高多少/货叉多高；电机使能 | 同上 |
| QUERY_SPEED | 速度多少/当前速度/多快 | speed 百分比（缺则 vel m/s） |
| QUERY_TASK | 当前任务/在干什么/任务进度 | current_routes 状态 |
| QUERY_ALARM | 告警/报警 | 告警状态词 |
| QUERY_ALARM_EXPLAIN | 为什么停/怎么回事/怎么了/什么故障 | 告警解释答案库 |
| UNKNOWN | 其余 | fail_unknown 话术 |

所有意图在执行前按类别检查：运动级（MOTION/FORK/TASK）需现场锁 + cabin 需唤醒武装 + 任务流运行中拒绝；STOP/QUERY/CONFIRM/CANCEL/FLOW_* 放行。

## 6. V2.1 控制台

手机端 `force:true`：没有车载屏配对，或 `console.allowRemoteForce=true` 时生效；已有车载屏且该开关为 `false`（默认）时按非强制处理。`POST /api/control/motor` 与 `POST /api/control/safe` 返回 `403 {"succeed":false,"error":"use_console"}`。

### 6.1 接入

| 方法 | 路径 | 认证 | 说明 |
|------|------|------|------|
| POST | /api/pair/local | 无 | body `{kioskToken}`。默认须来自本机回环地址。`console.allowLanKiosk` 为布尔 `true` 时不限制来源，会话仍是 `local:true`；默认 `false`，只用于调试，交付必须关闭。成功同 confirm，并 `local:true`。口令错 `403 invalid_kiosk`。开关关闭时非本机在校验口令前返回 `403 not_local` |
| POST | /api/pair/join | 无 | body `{ticket}`。核销一次性凭证，配对并强制取得现场锁。失败 `400 invalid_ticket` |
| GET | /api/pair/join-ticket | 车载屏 | `{ticket,expiresAt,url}`。url 含 `join=`。非车载屏 `403 not_local` |
| POST | /api/site/unlock | 配对 | 增加 `local:true`（仅车载屏，免现场码）。`force` 在车载屏、无车载屏配对、或 `allowRemoteForce` 时生效 |

### 6.2 控制与参数

除自检外都要配对。没有控制权返回 `403 no_site`。

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/console/selfcheck | 无需配对。`{ok,core,jarvis,rosbridge}`。rosbridge 一期为「二期接入」，不参与 ok |
| GET | /api/console/setup | `{completed,completedAt}` |
| POST | /api/console/setup/complete | 标记向导完成 |
| POST | /api/console/setup/reset | 需控制权 |
| GET | /api/console/status | 急停锁、避障、货叉忙、底盘动、限值（含 `limits.gyro:{heartbeatMs,watchdogMs,maxTrans,maxRot,requireAvoid,allowSpinInPlace}`）、`allowRemoteForce` |
| POST | /api/console/drive | `{direction,trans,start?}`。direction：`fwd/back/fwd_left/fwd_right/back_left/back_right/spin_left/spin_right` |
| POST | /api/console/drive/vector | 手机陀螺仪实车连续向量控车：`{trans,rot,start?,sessionId,seq}`。需现场锁（`403 no_site`）；强制避障开启（`409 avoid_disabled`）；与标定/自动定位/任务流/急停/货叉/手动模式互斥（`409`）；参数非法 `400 invalid_params`。服务端硬限幅（默认 `±1000 mm/s`、`±50`）、1000ms 专属看门狗、`sessionId/seq` 防乱序防松手复动；任意外部停车（语音 `STOP`、`/api/control/stop`、看门狗超时、急停、失锁抢占）即时失效会话。正常返回 `{succeed:true,trans,rot,watchdogMs,stopped?,ignored?}`（`trans=0,rot=0` 返回 `stopped:true` 并保持会话；过期/乱序/已停会话返回 HTTP 200 + `ignored:"stale_session"\|"stale_seq"\|"session_inactive"` 且不触发运动） |
| POST | /api/console/drive/stop | 松手停车（可选 `{sessionId}` 立即关闭对应体感会话防迟到包复动）；非点动运动态且标定/自动定位/货叉/任务流运行中返回 `ignored` 不误停活跃任务；若避障关着则恢复 |
| POST | /api/console/avoid | `{enabled,confirm?}`。关闭必须 confirm，车在动时 `409 robot_moving` |
| POST | /api/console/fork | `{axis:lift\|extend,mode:step\|target,delta?,pos?,confirm?}` |
| POST | /api/console/stop | 软停：停车、清货叉忙、恢复避障。不关电机 |
| POST | /api/console/estop | 任意已配对终端。停车、取消任务流、关电机、恢复避障 |
| POST | /api/console/estop/release | `{confirm:true}`，需控制权 |
| GET | /api/console/params | `{sections:{段:{editable,items}}}` |
| POST | /api/console/params | `{changes,confirm}`。按整段合并后下发 |
| GET | /api/console/params/backups | `{backups:[{id,ts,clientId}]}` |
| POST | /api/console/params/restore | `{backupId,confirm}` |
| GET | /api/console/params/log | `{log:[...]}` |

### 1.x 建图代理

core 把 `/api/mapping/{path}` 原样转到 `http://127.0.0.1:19010/api/v1/mapping/{path}`。GET 和 `POST /api/mapping/drafts/validate` 只需配对。`POST /api/mapping/tasks`、`POST /api/mapping/tasks/{id}/finish`、`POST /api/mapping/tasks/{id}/cancel`、`DELETE /api/mapping/maps/{id}` 还要现场锁，否则 `403 no_site`。建图服务没启动时 `502 mapping_unavailable`。

实时通道是 `/ws/mapping/tasks/{id}/live`。连接后 5 秒内发送 `{"type":"auth","pairToken"}`，口令无效则关闭码 4401。文本帧为 JSON（state、pose、trajectory、scan、stats），二进制帧是 `[u32 头长度][头 JSON][PNG]`。

建图服务自身的错误体是 `{"error":{"code","message","diagnosticId"}}`。code 取 `MAPPING_ENGINE_UNAVAILABLE`、`MAPPING_ENGINE_INCOMPATIBLE`、`MAPPING_INPUT_INVALID`、`MAPPING_CALIBRATION_MISSING`、`MAPPING_TASK_BUSY`、`MAPPING_TASK_START_FAILED`、`MAPPING_TASK_INTERRUPTED`、`MAPPING_RESULT_INVALID`。

常见错误：`409 estop/fork_busy/chassis_moving/flow_running/robot_moving`，`400 confirm_required/invalid_direction/invalid_params/not_supported`，`502` 车端失败。`invalid_params` 带 `details`。货叉 `confirm_required` 带 `current` 与 `target`。

## 7. V2.2 车载屏

全部需要已配对。设了密码后，写设置和改话术要带 `X-Hmi-Unlock`。密码只保护这些接口，不保护 `/api/flows`。

| 方法 | 路径 | 说明 |
|------|------|------|
| GET/PUT | /api/hmi/settings | 主题、音量、待机秒数、待机点、是否已设密码。非法值 `400 invalid_params`。未解锁 `403 locked` |
| POST | /api/hmi/password/verify | `{password}`。成功 `{token,expiresAt}`，10 分钟。错误 `401 bad_password`。连续 5 次 `429 locked` |
| POST | /api/hmi/password | `{old,new}`。`new` 为 4–12 位数字，空字符串表示清除。旧密码不对 `401 bad_password` |
| GET/PUT | /api/hmi/utterances | 可改话术。PUT `{key,text}`，`text` 为空表示恢复该键。占位符必须与默认一致 |
| POST | /api/hmi/utterances/reset-all | 清空全部覆盖 |
| GET | /api/hmi/info | 车辆编号、core 版本、提交号、车端摘要、建图服务是否可用 |
| GET | /api/hmi/history | `?limit=`，默认 50，上限 500。任务流终态记录；失败记录附加结构化 `failure`（同 `/api/flow-engine/status.lastFailure`）；栈板识别任务无论成功/失败/取消均自动归档 `palletDiag`（小阶段轨迹 `stageHistory`、失败前活跃阶段 `lastActiveStage`、攒帧数、局部观测与中轴偏差）与末帧第一视角快照 `palletSnapshot`（含 `imageKind="yolo_detect"|"live_rgb"`、`capturedAt`、`calibration`、`url`：YOLO 漏检或失败前跟丢时自动回退归档任务期间被动缓存的第一视角相机原图），图像经 `GET /api/history/{run_id}/pallet-snapshot`（Bearer 鉴权）读取并随记录删除/清理同步回收 |
| POST | /api/hmi/run-adhoc | 校验后写入隐藏任务 `hmi-adhoc` 并启动。占用 `409 already_running` |
| GET | /api/hmi/maps | 读取车端正式地图目录（默认 `/usr/local/urobot/params/map`，可配 `maps.jarvisMapDir`/`FORKAI_JARVIS_MAP_DIR`）与 `map.json`，对比车端 `/api/state.map_name` 返回同步态与卡片元数据 |
| GET | /api/hmi/maps/{name}/thumbnail | `?theme=dark\|light&v=`。返回按 `(path, mtime_ns, size, theme)` 缓存的 RGB8 PNG 缩略图 |
| GET | /api/hmi/maps/{name} | 读取单张正式地图完整 UMCL JSON 文档（供编辑器无损加载） |
| PUT | /api/hmi/maps/{name} | 原地保存正式地图（写入前在 core 数据目录做滚动备份，不污染车端地图目录）；`{data, reload?, reload3d?, map2dFromLocalization?}`。需密码解锁 + 本机或现场锁（否则 `403 locked`/`no_site`）；覆写当前生效地图前强制执行任务流/车端运动/路线/认知锁及 3D 加载中门控（`409`）。3D 当前生效地图若 `map2dFromLocalization` 相对保存前变化，返回 `transformChanged=true` 与 `needsLoc3dReload=true`（并在 core 数据目录持久化待重载标记，直到感知完成重载或切图/切 2D 收敛）；`reload=true` 且存在坐标变换时自动以 `reload_3d=true` 触发感知 3D 异步重载 |
| POST | /api/hmi/maps | 另存为新正式地图 `{name, data, overwrite?, activate?}`（默认重名 `409 map_exists`）。需密码解锁 + 本机或现场锁；`activate=true` 失败时如实返回 `activation.succeed=false` 与 `reloadError`/`reloadMessage` |
| POST | /api/hmi/maps/{name}/activate | 切换或热重载当前地图（可选 `{reload3d?: true}`）：需密码解锁 + 本机或现场锁 + 任务流与车端静止/空闲门控；2D 模式与 3D 同图仅改 `map_2d.json`（无待生效坐标变换）同步返回 `status="reloaded"`；3D 跨图切换、显式传 `reload3d=true` 或存在未生效的 `map2dFromLocalization` 坐标变换（`needsLoc3dReload=true`）时，由车端异步提交 `/locator_ros/load_map` 并立即返回 `status="loading"`（`accepted=true, reloaded=false`，不提前改 `map.json`），广播 `map_switch_started`；车端离线时仅原子写 `map.json` 并返回 `reloaded=false` |
| GET | /api/hmi/maps/localization-state | `?refresh=1` 可选实时刷新。查询车端 3D 定位与异步切图状态（转发 `jarvis GET /api/localization/state`，老车端降级读 `/api/state.localization_state`），返回分开的地图安装与定位跟踪字段（`phaseName/mapLoading/mapReady/mapEpoch/activeMapName/activeMapPath/lastMapError/detail/switchState/indexSaved`）；检测到异步切图刚生效时去重触发站点缓存失效与 `map_changed` 广播 |
| POST | /api/hmi/maps/save-index | `{name}`，需密码解锁 + 本机或现场锁。用于 3D 切图遇到 `index_save_failed`（“运行地图已切换，启动选择未保存”）后，由车端核对 `/locator_ros/get_localization_state` 活动地图一致再重试原子写 `map.json` |
| POST | /api/hmi/localize/auto | `{mode?: "auto"\|"preview"}`。一键自动定位校准：仅提取主激光 `laser` 逆变换回 `base_link`，与当前地图底图 `ObsPoints` 执行纯 NumPy 双分辨率由粗到精轮廓比对。`mode="auto"` 需本机或现场锁（否则 `403 no_site`）及静止/路线空闲/任务流空闲/3D fail-closed 安全门控；高置信无对称/走廊歧义直接下发 `/api/control/localize` 并按新位姿收敛+定位状态/健康/评分闭环验证（`status="succeeded"`）；存在对称/走廊滑移/低净空/低置信或未收敛时返回 Top-K 候选与对齐主激光预览点 `previewPoints`（`status="needs_confirm"` + `sessionId`，60s 有效）；单飞并发拦截 `409 auto_localize_busy` |
| POST | /api/hmi/localize/auto/confirm | `{sessionId, candidateIndex}`，需本机或现场锁。人工核对轮廓预览并选定候选后，先校验 `map_name`/`localization_mode`/`map_epoch` 并用当前实时主激光复核候选重合度（若预览窗口内车体已位移返回 `409 pose_stale_rescan_required`），再下发 `/api/control/localize` 并闭环验证（`succeeded` / `verify_failed`） |
| POST | /api/hmi/maps/publish-draft | 将 2D 建图草稿 `{draftId, targetName, overwrite?, activate?}` 规范 `MapRes` 后发布为车端正式地图（严格校验 `draftId` 防路径穿越）。正式地图不开放 `DELETE` 端点 |

## 8. 3D 自动标定工作台（后台调试屏 `/calibration` 与车载屏 `/hmi/calibration`）

全部需要已配对；`start`、`reset`、`apply-lidar3d`、`rollback` 需车载屏本机或持有现场锁（否则 `403 no_site`）；`stop` 任意已配对终端均可随时调用。`POST /api/control/calibration*` 旁路已封堵（返回 `403 use_calibration_api`）。车端 `/api/state` 与 `/ws/low` 透传只读 `calibration` 状态对象；标定进行中与 `/api/control/{drive,autodrive,route_nav,goto,scheduler,routes,localize}` 及 `/api/flows/{id}/start` 严格互斥（`409 calibration_running`）。

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | /api/calibration/status | 聚合车端标定状态、11 项步骤目录（底盘 5 项 + 2D 激光 3 项 + 3D 主激光 `CalLidar3dYaw`/`CalLidar3dSe2` + 货叉伸缩 `CalFork`，屏蔽空实现 `CalLaserY`）、实时真实参数值（`calibration`/`robot`/`laser` + `jarvis/sensors/lidars.json`）与节点就绪体检 |
| POST | /api/calibration/start | `{steps, voiceAlert?, dryRun?, options?}`。`dryRun` 默认 `false`（3D 主激光质检通过后自动备份并写回 `lidars.json`；传 `true` 仅干跑试测）；发车前自动创建参数与 `lidars.json` 快照，按步顺序先播完车载 TTS 安全提醒（离线回退 Piper）再启动车端单步 |
| POST | /api/calibration/stop | `{reason?}`。立即中止编排并下发车端 `/api/calibration/stop` + `/api/control/stop`（车端 1s 内刹停并唤醒 60s 静置等待） |
| POST | /api/calibration/reset | 将 `succeeded`/`failed`/`stopped` 复位回 `idle` |
| POST | /api/calibration/apply-lidar3d | 3D 干跑试测质检通过后，人工确认将缓存的 `delta_x_m/delta_y_m/delta_yaw_deg` 原子写回 `lidars.json` 并标记待重启 `urobot.service` |
| POST | /api/calibration/rollback | 静止门控下从本次标定前快照一键还原 `calibration`/`robot`/`laser` 与 `lidars.json` |
| GET | /api/calibration/history | `?limit=30`。返回 `services/core/data/calibration/history.jsonl` 历史记录与参数 Diff |

说明：`POST /api/control/map`、`/api/control/map_mode`、`/api/control/map_index` 直通代理已封堵（均返回 `403 use_hmi_maps`），统一收口至 `/api/hmi/maps/*`。`auto_drive` 路线节点为 `{"cmd":"auto_drive","start_name":"any","goal_name"}`。`wait` 为 `{"cmd":"wait","time"}`，`-1` 表示一直等待。完成判定见 `docs/requirements-v2.2-hmi.md`。事件 `hmi_settings` 在设置保存后广播；事件 `map_switch_started` 在 3D 异步切图受理时广播；事件 `map_changed`（`{name, reloaded, vehicleOnline, sameMap, needRelocalizeHint, indexSaved, ts}`）在切图或重载完成后广播，驱动全站地图视图与站点缓存同步刷新。

