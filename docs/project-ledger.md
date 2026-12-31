# forkAI V2 项目台账（Project Ledger）

| 项 | 内容 |
|---|---|
| 版本 | 1.0 |
| 建立日期 | 2026-08-11 |
| 定位 | **执行状态唯一动态事实来源**：阶段/任务进度、测试日消耗、证据链接、风险状态以本文为准。 |
| 基线关系 | `docs/project-plan-v2.md` 自 2026-08-11 起**冻结为计划基线**，其 §14 跟踪职能由本台账承接；任务定义（名称/预算/准出标准）与基线一致，不得修改。 |
| 更新规则 | 见 `.agents/skills/forkai-ledger/SKILL.md`；仅可更新：状态、测试日消耗、证据链接、阻塞原因、更新时间、里程碑/风险状态。 |

## 1. 阶段状态总览

| 阶段 | 周期 | 状态 | 测试日（预算/消耗） | 里程碑 | 备注 |
|---|---|---|---|---|---|
| 阶段 0 就绪期 | W1 | 已完成 | 0/0 | M0 | 0-1～0-3 已完成；M0 达成 |
| MVP 期 | W2–W3 | 未开始 | 4/0 | M1 | |
| 增量期 | W4–W7 | 未开始 | 10/0 | M2 | |
| Demo 期 | W8 | 未开始 | 1/0 | M3 | |
| 优化期 | W9–W10 | 未开始 | 4/0 | M4 | |
| 验收期 | W11–W12 | 未开始 | 4/0 | M5 | |
| 阶段 6 交接 | W12（并行） | 未开始 | 0/0 | — | |
| **合计** | 12 周 | — | **23/0** | — | 可用 33 天（W2 起每周≤3 天），余量 10 天 |

## 2. 里程碑

| 里程碑 | 时点 | 标志 | 状态 | 达成日期 |
|---|---|---|---|---|
| M0 就绪 | W1 末 | 真车预案签字 + RK3588 到位 + 计划批准 | 已达成 | 2026-08-12 |
| M1 MVP | W3 末 | 真车点动安全闭环 + RK3588 冒烟（首批 E5+E6 冒烟） | 未达成 | |
| M2 功能全开 | W7 末 | 六任务+两条任务流 E5 全记录，P1 关闭，C-04 闭环 | 未达成 | |
| M3 Demo 冻结 | W8 末 | 演示脚本定稿 + git tag | 未达成 | |
| M4 数据达标 | W10 末 | 试点成功率>95%、ASR<1s、P0/P1 清零 | 未达成 | |
| M5 验收放行 | W12 末 | test-report + 全量回归 + 用户验收签字 | 未达成 | |

## 3. 阶段任务台账

### 阶段 0 · 就绪期（W1，测试日预算 0）

| 编号 | 任务 | 负责方 | 测试日（预算/消耗） | 状态 | 准出标准 | 证据链接 | 阻塞原因 | 更新时间 |
|---|---|---|---|---|---|---|---|---|
| 0-1 | 真车测试预案（车型/载荷/场地/人员/急停/速度上限/停止条件） | 人 | 0/0 | 已完成 | 预案经用户签字 | docs/0-1-真车测试预案.md | | 2026-08-12 |
| 0-2 | RK3588 工控机到位（干净 Ubuntu 20.04） | 人 | 0/0 | 已完成 | 硬件就绪可装系统 | 用户确认（2026-08-12）：硬件就绪可装系统 | | 2026-08-12 |
| 0-3 | 周期计划评审与批准 | 用户 | 0/0 | 已完成 | 用户批准（M0） | 用户 2026-08-12 明确「批准计划」；docs/project-plan-v2.md | | 2026-08-12 |

### MVP 期（W2–W3，测试日预算 4）——"能在真车上安全地点动"

| 编号 | 任务 | 负责方 | 测试日（预算/消耗） | 状态 | 准出标准 | 证据链接 | 阻塞原因 | 更新时间 |
|---|---|---|---|---|---|---|---|---|
| 1-1 | 真车 route 语义验证（scheduler 下发/受理/TEMP_DEFAULT 复位/失败表达，`_judge_node` 复核） | AI+人 | 1/0 | 未开始 | 实测记录，映射确认或修正（E5） | | | |
| 1-2 | HIL 台架验证（drive/stop/货叉接口、时序与故障） | 人 | 1/0 | 未开始 | 台架记录（E4） | | | |
| 1-3 | 点动+看门狗+急停联动真车（低速隔离区） | 人 | 1/0 | 未开始 | E5：看门狗 2s 自停、estop 退锁+播报 | | | |
| 1-4 | 配对/现场锁真车全流程（扫码→解锁→点动→释放） | 人 | 0.5/0 | 未开始 | E5 走通记录 | | | |
| 1-5 | RK3588 部署冒烟 + llama.cpp aarch64 源码编译（b10256） | AI（人机协同） | 0.5/0 | 未开始 | systemd 双单元拉起，冒烟通过 | | | |
| 1-6 | MVP 出口评审（含 plan 步骤 22 复核） | 用户 | 0/0 | 未开始 | M1 签字 | | | |

### 增量期（W4–W7，测试日预算 10）——功能全开

| 编号 | 任务 | 负责方 | 测试日（预算/消耗） | 状态 | 准出标准 | 证据链接 | 阻塞原因 | 更新时间 |
|---|---|---|---|---|---|---|---|---|
| 2-1 | 六任务真车逐项（head/focklift/follow_back/get_pallet/charge/drive） | AI 准备+人测试 | 3/0 | 未开始 | 每任务 E5（正常/失败/停止） | | | |
| 2-2 | follow_back/get_pallet 完成语义真车复核（**关闭 P1 R-01**） | AI+人 | 1/0 | 未开始 | 判定策略确认或修正并回归 | | | |
| 2-3 | 两条完整任务流真车（分支/暂停/继续/取消/异常恢复） | 人 | 2/0 | 未开始 | E5 记录；test-report 初稿 | | | |
| 2-4 | LLM 选型定案（0.5B vs 1.5B，黄金语料+直测对比、内存水位） | AI | 0.5/0 | 未开始 | 选型记录与回归 | | | |
| 2-5 | 站点名大小写口径 + 音区实测唤醒率 | 人 | 1/0 | 未开始 | 现场数据记录；不达标调热词/阈值 | | | |
| 2-6 | 并行组编辑器闭环（FlowEditor 支持 parallel_groups + 真实并发联调） | AI | 1/0 | 未开始 | 编辑器 e2e + 并发任务流 E5 | | | |
| 2-7 | cabin 常听真机实测（ALSA 麦、唤醒武装、免唤醒窗口） | AI+人 | 1/0 | 未开始 | 实测记录；配置定案 | | | |
| 2-8 | 提示音/话术真机听感初调 | 人 | 0.5/0 | 未开始 | 听感记录 | | | |

### Demo 期（W8，测试日预算 1）——演示冻结

| 编号 | 任务 | 负责方 | 测试日（预算/消耗） | 状态 | 准出标准 | 证据链接 | 阻塞原因 | 更新时间 |
|---|---|---|---|---|---|---|---|---|
| 3-1 | 演示脚本与场景编排（点动→任务→任务流→问答→异常演示） | AI 编排+人演练 | 0.5/0 | 未开始 | 脚本评审通过 | | | |
| 3-2 | 话术/提示音真机听感定稿（音量/音色/前导静音） | 人 | 0.5/0 | 未开始 | 听感定稿记录 | | | |
| 3-3 | 演示环境固化（车型参数/地图/充电桩位/电量基线） | 人 | 0/0 | 未开始 | 环境清单 | | | |
| 3-4 | 冻结：git tag + 回滚预案 | AI | 0/0 | 未开始 | tag 与回滚步骤（M3） | | | |

### 优化期（W9–W10，测试日预算 4）——数据达标

| 编号 | 任务 | 负责方 | 测试日（预算/消耗） | 状态 | 准出标准 | 证据链接 | 阻塞原因 | 更新时间 |
|---|---|---|---|---|---|---|---|---|
| 4-1 | 试点 1 天连续运行压测（成功率>95%、ASR<1s） | 人 | 1/0 | 未开始 | 试点数据报告 | | | |
| 4-2 | soak 长跑 + 故障注入扩展（真车噪声/WS 闪断/畸形数据） | AI+人 | 1/0 | 未开始 | 稳定性记录 | | | |
| 4-3 | RK3588 性能调优（ASR RTF/线程、llama.cpp 参数、内存水位） | AI | 1/0 | 未开始 | RTF<1 实测（E6）；无 OOM | | | |
| 4-4 | 噪声/唤醒率调优（基于增量期现场数据） | AI | 1/0 | 未开始 | 唤醒率复测记录 | | | |
| 4-5 | 试点缺陷修复（P0/P1 清零，P2 登记责任人与关闭条件） | AI | —/0 | 未开始 | 缺陷清单状态 | | | |

### 验收期（W11–W12，测试日预算 4）——证据收口

| 编号 | 任务 | 负责方 | 测试日（预算/消耗） | 状态 | 准出标准 | 证据链接 | 阻塞原因 | 更新时间 |
|---|---|---|---|---|---|---|---|---|
| 5-1 | 干净环境离线部署演练（`.offline-assets/` 全流程重装+冒烟） | AI+人 | 1/0 | 未开始 | 部署演练记录（E6） | | | |
| 5-2 | 真车+目标机全量回归（NLU/week2/3/4/协议/e2e 按验证矩阵） | AI+人 | 2/0 | 未开始 | 回归报告（含未执行项说明） | | | |
| 5-3 | `docs/test-report.md` 填写 + `acceptance-v2.md` 未闭环项更新 | AI | 0/0 | 未开始 | 报告成文 | | | |
| 5-4 | 验收评审（按 PRD §7 逐项过证据） | 用户+各部门 | 1/0 | 未开始 | M5 用户验收签字 | | | |

### 阶段 6 · 发布与运维交接（W12 并行收尾，测试日预算 0）

| 编号 | 任务 | 负责方 | 测试日（预算/消耗） | 状态 | 准出标准 | 证据链接 | 阻塞原因 | 更新时间 |
|---|---|---|---|---|---|---|---|---|
| 6-1 | 用户手册/运维手册更新（systemd/日志/回滚/FAQ） | AI | 0/0 | 未开始 | user-manual 与 deploy/README 更新 | | | |
| 6-2 | 操作员培训（语音指令表/配对解锁/异常处置） | 人 | 0/0 | 未开始 | 培训记录 | | | |
| 6-3 | 现场值守与试用安排 | 人 | 0/0 | 未开始 | 值守表 | | | |
| 6-4 | V2.1 backlog 移交（1.5B 跟踪、R-03 会话持久化、R-04 mock autodrive、D-01~D-06 修复） | AI | 0/0 | 未开始 | backlog 清单入库 | | | |

## 4. 风险跟踪

| 编号 | 风险 | 等级 | 落位阶段 | 状态 | 备注 |
|---|---|---|---|---|---|
| R-01 | follow_back/get_pallet 完成语义仅靠 route 消失 | P1 | MVP→增量 | 开放 | 软件层已于 2026-12-02 通过 `jarvis-fork`（`27500560`+`6f099191`）`faults.task_error`+`last_route_result` 与 `FlowEngine` 归因完成 E1/E2/E3 修复；须经任务 1-1/2-2 E5 真车实测后关闭 |
| R-02 | LLM 0.5B 不稳 | P2 | 增量 | 开放 | 任务 2-4 定案 |
| R-03 | 会话全内存，core 重启失效 | P2 | 验收期知会 | 开放 | 本轮接受；V2.1 评估 |
| R-04 | mock 无 autodrive 分支 | P3 | 不影响主线 | 开放 | V2.1 补 |
| R-05 | 并行组编辑器缺口 | P2 | 增量 | 开放 | C-04 本轮闭环，任务 2-6 |
| R-08 | 提示音/话术真机听感未验 | P3 | 增量→Demo | 开放 | 提示音已移除，仅余音色/音量听感 |
| P-01 | 真车窗口临时不可用 | P2 | 全程 | 开放 | AI 任务重排；余量 10 天吸收 |
| P-02 | cabin 音区唤醒率不达标 | P2 | 增量 | 开放 | 调优；仍不达标降级 PTT 为主 |
| P-03 | RK3588 ASR RTF 不达标 | P1 | 优化 | 开放 | 调优；不达标触发 L3 变更评审 |
| C-R1 | 按住期间约 200ms 重发 drive，车端每次可能重激活 safedrive，平顺性未知 | P1 | V2.1 一期 | 开放 | 真车未验 |
| C-R2 | trans 速度口径：车端源码乘 speed/100，mock 把 trans 当 mm/s | P1 | V2.1 一期 | 开放 | 需真车标定 |
| C-R3 | 避障开关是车端全局状态，关避障期间 core 崩溃要等重启才恢复 | P1 | V2.1 一期 | 开放 | 启动时会强制恢复 |
| C-R4 | 软件急停靠关电机关实现，行驶中断电机是滑行还是制动未知 | P1 | V2.1 一期 | 开放 | 不替代物理急停 |
| C-R5 | 车端 :8080 无鉴权，局域网可绕过 core 门控 | P1 | 现存 | 开放 | 需车端改为只监听本机，跨仓，不在本期 |
| C-R6 | R1500 原地转向未经真车验证 | P2 | V2.1 一期 | 开放 | 界面已保留八个方向 |
| C-R7 | 扫码凭证 120 秒内可被拍下冒用 | P2 | V2.1 一期 | 开放 | 一次性且新签发顶替旧凭证 |
| C-R8 | 屏幕配网软件已按计划实现，真车 WiFi/5G 仍未验证 | P2 | V2.1 | 开放 | 服务器版不启用 NetworkManager；真车未验 |

## 5. 计划变更记录

> 任务定义变更、新增任务、阶段边界调整属 L3，须用户批准后登记此表并同步说明。

| 日期 | 变更内容 | 批准人 | 备注 |
|---|---|---|---|
| 2026-08-11 | 台账建立，初始内容转录自 `project-plan-v2.md`（34 项任务） | — | 初始状态全部"未开始"；计划当时仍为待批准 |
| 2026-08-12 | 周期计划 v1.0 批准生效（任务 0-3 / M0） | 用户（xbl） | 用户明确「批准计划」；批准日为 W1 起点（C-05） |
| 2026-09-10 | TTS 云端增强（路线 B）：缓存+CosyVoice2、piper 兜底；删除提示音；§2.8 改为 ASR/NLU 全离线、TTS 联网增强 | 用户（xbl） | 进入执行模式批准本计划 |
| 2026-09-10 | PTT 云端 ASR + 云端 LLM 兜底；界面可选模型并测延迟；停用常听/CabinListener/文本车载通道；§2.8 改为 ASR/NLU/TTS 联网增强 | 用户（xbl） | 进入执行模式批准本计划 |
| 2026-10-19 | 计划外：可观测与战术终端界面（统一追踪、trace/mission 事件、主界面悬浮 HUD）。不改变车辆动作与安全语义 | 用户（xbl） | 进入执行模式批准本计划 |
| 2026-10-20 | 新增 V2.1 控制台扩展线（不计入基线 34 项）：一期车载屏外壳、开机自检、扫码接入、初始向导、基本控制、参数。不改 `project-plan-v2.md` | 用户（xbl） | 进入执行模式批准该计划；二期、三期未开始 |
| 2026-10-20 | V2.1 现场锁：没有车载屏配对时，已配对终端确认后可抢占。有车载屏时手机仍不能抢占 | 用户（xbl） | 用户要求无车载屏时直接解锁 |
| 2026-11-16 | 新增 V2.2 车载屏 HMI 扩展线（不计入基线 34 项）：车载屏完成向导后只显示 `/hmi`；车载屏不提供软件急停按钮，改为急停横幅（含「解除软件急停」）；任务流新增 `auto_drive`、`wait` 节点（一直等待以 `stop` 结束）；返回待机点/充电桩只需已配对并二次确认。需求见 `docs/requirements-v2.2-hmi.md` | 用户（xbl） | 进入执行模式批准该计划（L3 第 1–5 项） |
| 2026-12-02 | V2.2 车载屏执行视图与待机联动增强（不计入基线 34 项）：① 跨仓在 `/api/state` 与 `/ws/low` 透传只读字段 `truck_state` 并保留 `JWebService.cpp` `TruckState::EStop > lost` 急停优先级收紧；② 执行视图遇避障/定位丢失/断连时原地切双栏车体四向警示态（仍无按钮），解除后恢复简洁大字；③ 待机眼睛屏遇 `lost`/`stuck` 自动唤醒回首页展示告警 | 用户（xbl） | 同步更新 `docs/requirements-v2.2-hmi.md` 与 `docs/tdd.md` |
| 2026-12-02 | 跨仓车端故障码与任务失败可视化闭环（不计入基线 34 项）：① 车端 `jarvis-fork`（分支 `xbl/r1500/cognition-pick-place-sim`，`27500560`+`6f099191`）在 `/api/state` 与 `/ws/low` 新增只读 `faults`（运行态/初始化失败 `ERROR0511`/`JFault` 多设备按 `device:code` 保留/带 `seq` 的 `task_error`/`JRoutes` `last_route_result`），`PrintErrorLog` 未登记码默认放行并补齐 `params/service/fault.json`（对齐实施文档 §6.1）；② `forkai-core` 新增统一 105 码中文字典与 `/api/hmi/fault-catalog`、修复 `follow_back`/`get_pallet` 假成功、新增急停硬中止与语音 `STOP` 停机安全闭环、`/api/flow-engine/ack-failure` 确认闭环、失败原因落盘 `history.jsonl`；③ 语音策略选 B（任务流失败不主动播 TTS 避免与 `JFltSpeaker` 抢声道，仅 `QUERY_ALARM_EXPLAIN` 问询播报）；④ `/hmi` 新增手动锁存失败留屏卡（`z=56 < 急停 60`）、故障抽屉（`z=58`）、执行中故障切双栏警示、任务记录展开排查、诊断页当前故障卡片 | 用户（xbl） | 四项设计决策经用户明确批准；同步更新 `docs/api-v2.md`、`docs/tdd.md`、`docs/requirements-v2.2-hmi.md` |
| 2026-12-09 | L3 跨仓统一 2D/3D 车端地图管理与独立定位模式切换（不计入基线 34 项）：① 所有运行地图统一收口 `/usr/local/urobot/params/map/`（2D 单文件 `*.json` 与 3D 运行地图包 `<asset-id>/project.json` 共存共用 `map.json`），独立以 `map_mode.json` 作为 `2d`/`3d` 定位模式真值且界面可切换，绝不读写同事的 `localization.json`；② `jarvis-fork` 扩展 `JMapUmcl` 统一解析 `*.json` 与 schema 2 包并收口全部 2D 消费者路径，新增 `/api/control/map_mode` 与 `/api/state.localization_mode`，同 3D 图改 `map_2d.json` 仅热重载 2D 路网、跨 3D 图切换预留 `ReloadLocalization3d` 钩子；③ `forkai-core` 合并统一目录服务、共享写锁、封堵 `/api/control/map_mode` 旁路并按 3D 资产隔离备份；④ `apps/web` 将统一车端地图管理、2D/3D 模式切换与发布同步开放给车载屏 `/hmi/maps` 与手机/PC `/mapping`（正式地图均禁删） | 用户（xbl） | 方案与五项决策经用户明确批准；`jarvis-fork` 由用户自行在目标 ROS 环境编译部署 |
| 2026-12-03 | L3 跨仓车端地图管理、缓存热刷新与触屏编辑器 1~3 层改造（不计入基线 34 项）：① 车端 `jarvis-fork`（直接修改分支 `xbl/r1500/cognition-pick-place-sim`）加固 `JWebService::SetMap`/`IsMoving`（独立切图锁、实时模式/角速度/调度/认知锁门控、同图原地编辑 MD5 校验重载与失败回滚）、`JMap`/`JMapUmcl`（锁外解析原子 swap 与元数据锁）、`FltTask`（原子忙标志与缩锁）、`JInfo`/`JInfoArea`（原子标记消除 AB-BA 死锁与按 MD5 重置区域状态）、`JActSecure`（按 MD5 刷新 `LaserShrinkArea` 并 fail-safe）；② `forkai-core` 新增 `VehicleMapService` 与 `/api/hmi/maps*`（缩略图 PNG 缓存、原地保存滚动备份、另存为、草稿发布、正式地图禁删、封堵 `/api/control/map` 旁路、本机/现场锁与安全门控、事件 `map_changed` 广播及 `JarvisClient` 代次缓存失效）；③ 前端 `/hmi/maps` 改为车端正式地图缩略图列表主视图 + 右上角「+ 新建地图 / 建图草稿」，`MapEditor` 落地 UMCL-v3 无损回写、28 万点离屏渲染与空间索引、悬浮抽屉与 8px 触屏防误拖、当前图车体叠加/车位打点、可视化连线与全站联动刷新 | 用户（xbl） | 切换联动方案、编辑当前图重载提示、正式地图禁删、编辑器 1~3 层范围与 `jarvis-fork` 直接改分支均经用户明确批准；同步更新 `docs/requirements-v2.2-hmi.md`、`docs/api-v2.md`、`docs/tdd.md` |
| 2026-12-22 | L2 跨仓车载屏首页座舱优化与车速/舵轮仪表盘（不计入基线 34 项）：① 车端 `jarvis-fork`（`RobotRosForklift` 原子化 `_recvT/_recvV` + `mHasSteerData`，`JWebService::BuildHighFreqState`/`BuildFullState` 新增只读 `steer_angle`（度，左正右负）与 `wheel_speed`（mm/s））；② `mock-jarvis` 同步模拟与 `protocol_conformance.py` 新增 `(l)` 协议验证（24/24 PASS）；③ 前端移除首页重复电量卡与 `JARVIS_FLT` 代号，新增方案 A 宽幅联体「当前车速 + 舵轮转角」仪表带（老车端无字段降级 `--`），汉化 `Stop,Stopped`，修复千分制定位分 `940 → 94%` 与 `<60%` 告警口径，升级通栏可点击「当前地图」条（去后缀+2D/3D 标），补充右侧入口上下文胶囊与 Dock 发车/页面分组视觉区分 | 用户（xbl） | 方案 A、跨仓透出 `steer_angle`（左正右负）、千分制定位分与全部首页优化项均经用户明确批准；真车编译部署与 E5 实测待执行 |
| 2026-12-22 | L3 开机直进与 ROS 底层驱动器故障/电量只读旁路（不计入基线 34 项）：① 车载屏永不播放开场动画，后台调试屏仅首次进入播放（`localStorage` 记 `forkai_intro_seen`）；② 车载屏不再阻塞等待 `jarvis-g` 启动、核心就绪即秒进首页且 `jarvis-g` 上线后 WS 自动重连补拉地图/参数，后台调试屏（PC/手机）在 `jarvis-g` 未启动时继续停在自检页等待并自动重试（并在自检卡片透出直连驱动与电量）；③ `forkai-core` 新增只读 ROS Noetic 子进程旁路（`ros_driver_watcher.py` + `driver_direct.py`）直连 `/jrobot_status` 与 `/jfault`，在 `jarvis-g` 未启动或离线期间经 `/ws/events` 与 `/api/console/status` 实时透出底层驱动错误码与电量（`EQ`），上线后无缝切换防重 | 用户（xbl） | 整体方案、后台调试屏保留自检等待与 `EQ` 电量透出均经用户明确批准；同步更新 `docs/requirements-v2.2-hmi.md` 与 `docs/api-v2.md`，已于测试车完成真实 ROS 旁路 E5 实测并清理还原 |
| 2026-12-23 | L3 跨仓接入 Traverse 3D 定位异步热切图服务（不计入基线 34 项）：① 采用方案 A，在 `jarvis-fork` 同步车端 `jarvis_msgs/{LoadMap,GetLocalizationState}*.h`（6 头文件），3D 模式下 `SensorRos::PubMap` 跳过 `/jmap` 发布避免冲突；② `JWebService` 新增单线程后台有界 RPC 调度与监控线程（`Loc3dMonitorLoop`）、运动互锁与落盘前二次静止门控、异步 `SetMap`（传 `project.json` 顶层 `name` + 规范绝对路径，立即返回 `status="loading"`，严格按 6 项生效条件确认后再切 2D 路网并严格双字段原子写 `map.json`）、`/api/localization/state` 与 `/api/control/map_index`（核对活动地图后重试写索引），`/api/state` 与 `/ws/low` 透出 `localization_state`；③ `forkai-core` 封堵 `/api/control/map_index` 旁路、新增 `/api/hmi/maps/localization-state` 与 `/api/hmi/maps/save-index`、严检车端 `succeed===True` 防空响应写盘；④ `mock-jarvis` 与 `apps/web` 完成 3D 异步轮询、地图安装与定位跟踪（`WAITING_INITIAL_POSE` vs `TRACKING`）分离展示、异常阻断与「启动选择未保存」一键重试闭环（本次仅做 3D 模式，2D 保持不变） | 用户（xbl） | 方案 A、3D 模式停发 `/jmap`、异步轮询 `localization_state` 与仅做 3D 模式均经用户明确批准；同步更新 `docs/api-v2.md` 与 `docs/tdd.md`；已于 172.10.25.151 完成 ARM64 编译部署及静止态 E5 实车联调（同图重载/跨 3D 图异步来回切换/`save-index`/0 `/jmap` 发布/恢复 `TRACKING` 全部通过） |
| 2026-12-23 | L3 定位状态双端展示（Traverse-3D-Status）与主激光轮廓一键自动定位闭环（不计入基线 34 项）：① 按 `Traverse-3D-Status.md` §03–04 落地统一前端判读 `apps/web/src/utils/localization.ts` 覆盖车载屏（`HmiStatusBar`/`HmiHome`/`HmiMaps`/`HmiAutoLocalizeModal`）与后台调试屏（`StatusPanel`/`CanvasView`）：`TRACKING` 且健康无报错仅简显「定位成功」、加载/初始化简显「定位中」，其余阶段、服务不可用（「定位状态未知」+ 上次成功查询时间，仅 `phase=100` 显示 `ERROR`）或降级/丢失展开具体阶段与说明，3D 模式优先显示 `active_map_name`，手动模式下不遮蔽校准入口；② 后端新增纯 NumPy `services/core/app/hmi/auto_localize.py` 及 `/api/hmi/localize/auto{,/confirm}`：仅用主激光 `laser` 轮廓比对当前底图 `ObsPoints`（双分辨率精确 EDT + 防单峰吞噬 + 动态大图步长 + 双线性精修 + 净空/对称/走廊滑移判定），高置信无歧义自动触发 `/api/control/localize` 并校验新位姿收敛+定位状态健康+评分闭环，存在对称/走廊/低置信时返回 Top-K 候选在后台地图与车载屏弹窗叠加主激光轮廓预览待人工切换候选与确认（确认前实时复核激光防位移 TOCTOU）；③ 3D 服务不可达与缺失运动遥测严格 fail-closed，远程客户端写位姿需现场锁，并与切图/任务流/运动控制互斥；非 Kiosk `/mapping` 弹窗避开顶栏软件急停 | 用户（xbl） | 三项 L3 决策（高置信自动闭环+歧义/低置信预览确认、仅用主激光 `laser` 且双端提供一键入口、正常简显/加载中简显/异常展开口径）均经用户明确批准；同步更新 `docs/api-v2.md` 与 `docs/tdd.md`；六部门两轮独立复核通过（零未关闭 P0/P1）；真车静止态实测与 RK3588 性能待验 |
| 2026-12-23 | L3 现场锁抢占规则调整（不计入基线 34 项）：车载屏在线时也允许 PC/手机后台调试屏之间互相确认抢占控制权；但当车载屏本屏持有控制权时，远程 PC/手机仍始终禁止抢占（返回 `409 held`、`holderIsLocal=true, canForce=false`），车载屏本屏继续保持随时强制收回权限 | 用户（xbl） | 用户明确批准；同步更新 `SessionManager.remote_force_allowed`、`/api/site/unlock`、`App.vue` 与 `console_test.py` |
| 2026-12-24 | L2/L3 跨仓栈板识别地图位姿叠层与调试屏第一视角相机（不计入基线 34 项）：① 车端 `jarvis-fork`（分支 `deploy/r1500/easyfork`）新增只读遥测 `JPalletPosePublisher` 并在 `JActFltPalletRec`/`JActFltBackGoto`/`JModeFollowBack`/`JWebService` 通过 `/ws/high` 与 `/api/state` 透出 `pallet_detect`（前沿面中心位姿、外法线、KF 融合位姿、原始单帧散点与相机局部坐标、控制器参考线 `ref_line`、结束冻结 `odom→map` 防重定位漂移、无观测省略兼容老车端；零修改运动/安全控制环路）；② `forkai-core` 新增按需懒启动 `PalletCameraService` + 只读 ROS Noetic 子进程 `ros_pallet_cam_watcher.py`（订阅 `/vzense_camera_node/{rgb,depth}/image_raw`，默认被动不干扰 `/pallet_camera_node`，空闲态允许持锁开启预览 `/vzense_camera_node/enable`，任务中/通信异常严格 Fail-Closed `409`/`503` 与所有权让出，无 ROS 开发机降级模拟 PNG 帧），新增 `/api/console/pallet-camera/{status,enable}` 与 `WS /ws/console/pallet-camera`；③ `apps/web` 后台调试屏地图叠加完整诊断层（KF 栈板主体与插孔、1200mm 默认虚线标注、原始观测散点与虚影、`ref_line`、实时横向/航向偏差读数、任务后保留与手动清除）及可折叠第一视角浮窗（RGB/Depth 切换、预览开关、十字准星与偏差联动） | 用户（xbl） | 五项核心设计决策（完整诊断层、任务后保留+手动清除、1200mm 默认深度、跨仓改造、被动订阅+空闲手动预览且任务中锁死）均经用户明确批准；同步更新 `docs/api-v2.md` 与 `docs/tdd.md`；六部门两轮独立交叉复核完成（零未关闭 P0/P1）；`jarvis-fork` 目标机 CMake 编译与 E5/E6 真车实测待执行 |
| 2026-12-30 | L3 跨仓 3D 自动标定工作台（含底盘运动 5 步 + 2D 激光 3 步 + 3D 主激光 Yaw/SE(2) 2 步 + 独立货叉伸缩 `cal_fork` 1 步，屏蔽空 `CalLaserY`，不计入基线 34 项）：① 车端 `jarvis-fork`（直接增量改分支 `deploy/r1500/easyfork`，不动 `JLidar3DYawCalibrator` 算法核）打通 `JAutoCalibration` + `JModeForkCalibration`（修复多次标定计数器未重置、线程安全 `GetProgress`/`PrepareForRun`/`runSeq` 与 `Stop()` 硬件停叉帧）+ `JWebService`/`JWebHttpServer` 新增 `/api/calibration/{status,start,stop,reset,apply_lidar3d}` 与 `/ws/low` 透出 `calibration`，修复 `StopCalibration()` 即时刹停、`WaitInterruptibleMs()` 60s 可中断回稳与每 200ms 安全门控复核、`ActiveModeSafe()` 防停机复动、终态零空转、内存缓存 `lidars.json` 零磁盘 I/O 及车端双向运动/切图/配参互斥；② `forkai-core` 新增 `CalibrationService` 与 `/api/calibration/*`（3D 外参默认自动写入 `dryRun=false` 且支持干跑后一键 `apply-lidar3d`、按步先播完车载 TTS 安全提醒再发车且支持离线 Piper 回退、同步 17 条话术、自动快照与一键回滚、封堵 `/api/control/calibration*` 旁路、与控制/任务流/语音/HMI/配参全链路双向互斥及软停/急停/语音 `STOP` 联动、车载屏本机放行 `urobot.service` 重启）；③ `apps/web` 基于真实 `r15-forklift.glb`（754 节点按真车机械部件命名高亮与动画、3D→2D 实时真实参数浮标、限帧与 `prefers-reduced-motion` 按需渲染）落地双屏工作台 `/calibration` 与 `/hmi/calibration`（含密码锁与重启进度引导） | 用户（xbl） | 3D 视口中心设计、3D 外参默认自动写入、按步语音安全播报编排、`jarvis-fork` 分支增量改动边界与 `urobot.service` 重启口径均经用户明确批准；同步更新 `docs/api-v2.md`、`docs/tdd.md`、`docs/utterance-table.md`；五部门两轮独立交叉复核完成（系统架构/AI 语音通过，功能安全/车端协议/质量与发布有条件通过，零未关闭 P0/P1）；`jarvis-fork` 目标机 ROS CMake 编译与真车 E5/RK3588 E6 实测待用户另行批准后执行 |
| 2026-12-31 | L3 手机陀螺仪接入实车连续向量控车（不改 `jarvis-fork` C++，不计入基线 34 项）：① 后端 `forkai-core` 新增 `POST /api/console/drive/vector`、`core.config.yaml` 独立 `console.gyro` 限值（按用户实测反馈将线速硬上限上调至 `1000 mm/s`、转向硬上限 `50`、200ms 心跳、1000ms 专属看门狗、强制避障开启、允许原地转向，且 `JarvisClient.control("drive")` 不清空状态缓存降低 RTT），扩展 `MotionWatchdog` 支持按次 `timeout_ms` + `asyncio.Lock` 串行 + 单调 `_gen` + 失败 200ms×10 重试 + `on_any_stop` 联动外部停机（语音 `STOP`/KWS 急停词/`/api/control/stop`/看门狗超时即时关闭向量会话），补齐 `sessionId/seq` 防乱序防松手复动、失锁/抢占（HTTP + 语音）即停与非运动态 `drive_stop` 防误停；② 前端 `apps/web` 升级 `GyroDriveSandbox` 与 `useGyroSandbox` 为「沙盒演练 / 实车控制」双模式（每次进页默认沙盒、切实车二次弹窗确认、严禁拖拽模拟控车、串行单在途请求令牌 + `AbortController`、死区即时刹停、IMU 断流 1500ms 自动停车、修复姿态突变误触发改用相邻原始倾角比较 55°/700°/s/15° 下限与 28 m/s² 脱手冲击阈值且支持手动开关、多指误触静默忽略不重标零点、万向锁阈值放宽至 84° 与 `keepalive` 卸载停机） | 用户（xbl） | 初始 L3 边界及后续实测调优（线速上限 1000 mm/s、放宽姿态突变与防误停阈值）均经用户明确批准；同步更新 `docs/api-v2.md`；功能安全部、系统架构部与车端协议部完成两轮独立复审并均给出「有条件通过」（零未关闭 P0/P1/P2）；真车 E5/RK3588 实测待用户另行批准后执行 |

## 6. V2.1 控制台扩展线

> 不计入 §1 的 34 项任务，也不计入测试日合计。需求见 `docs/requirements-v2.1-console.md`。

| 编号 | 任务 | 负责方 | 测试日（预算/消耗） | 状态 | 准出标准 | 证据链接 | 阻塞原因 | 更新时间 |
|---|---|---|---|---|---|---|---|---|
| V21-1 | 一期：外壳导航、开机自检、扫码接入、初始向导、基本控制、参数 | AI | 0/0 | 进行中 | Mock+浏览器通过；真车动作另计 E5 | 2026-12-31 手机陀螺仪实车连续向量控车（L3，含按用户实测反馈上调上限至 `1000 mm/s`、看门狗 `1000ms`、修复姿态突变误停与 IMU 鲜度放宽至 `1500ms`）：`services/core/scripts/gyro_safety_unit_test.py` 3/3 PASS（E1）、`apps/web` `vue-tsc -b` + `vite build` 0 错（E1）、`scripts/console_test.py` 26/26 PASS（E2，含新增 #17~#23 1000mm/s 限幅/原地转/死区即停/防乱序复动/1000ms 看门狗/关避障与手动拒绝/失锁抢占即停/语音与 `/api/control/stop` 打断防复动/旧会话 stop 防污染）、`protocol_conformance.py` 26/26 PASS（E2）、Playwright `08-control.spec.ts` 3/3 PASS（E3，含用例 8c 沙盒默认/确认切实车/禁拖拽/较快倾角不误停/死区即停/松手停/多指静默忽略/IMU 断流 1500ms 停）；功能安全部与系统架构/车端协议部两轮独立复审均「有条件通过」（零未关闭 P0/P1/P2）；同步更新 `docs/api-v2.md`。历史记录：`scripts/console_test.py` 16/16；`protocol_conformance.py` 7/7；e2e 01/02/04/05/06/07/08/09/10 通过 | C-R1～C-R4、C-R6 真车未验；2026-12-31 陀螺仪实车控车 E5（1000mm/s 与 200ms 连续向量平顺性、`trans*speed/100` 起步死区、原地转向、后退转向符号、避障触发、1000ms 断联刹停距离、语音/物理急停不复动、iOS/Android HTTPS `:19443` 兼容）与 RK3588 E6 单帧 RTT 待验 | 2026-12-31 |
| V21-2 | 二期：rosbridge、故障列表、部件自检、诊断包 | AI | 0/0 | 未开始 | 车端话题清单确认后另定 | | 等车端同事 | |
| V21-3 | 三期：建图页、外部日志分析 | AI | 0/0 | 进行中 | 协议与外部接口确定后另定 | 2026-12-30 跨仓 3D 自动标定工作台（含 3D 主激光外参 + `cal_fork` + 动作前车载语音播报）：① 软件验证：`jarvis-fork` `JLidar3DYawCalibrator` 37/37 单测通过（E1）、`services/core/scripts/calibration_test.py` 34/34 PASS（E2，含 3D SE(2) 默认自动写入/干跑一键应用/`CalFork`/语音安全播报/回滚/全链路 `control+console+hmi+params+voice` 互斥/软停与语音 `STOP` 中止/手动与充电拦截/车载屏本机重启权限）、`services/core/scripts/protocol_conformance.py` 26/26 PASS（E2）、`services/core/scripts/nlu_corpus_test.py` 210/210 PASS（E1）、`apps/web` `vue-tsc -b` + `vite build` 0 错（E1）、Playwright `09-params.spec.ts` + `26-calibration.spec.ts` 4/4 PASS（E3，覆盖 `/calibration` 与 `/hmi/calibration` 双屏 `r15-forklift.glb` 3D 舞台）；② 五部门（系统架构、AI 语音、功能安全、车端协议、质量与发布）完成两轮独立交叉复核，第一轮查出的 3 项 P0、7 项 P1 与 6 项 P2 全部闭环复验通过（零未关闭 P0/P1）；同步更新 `docs/api-v2.md`、`docs/tdd.md`、`docs/utterance-table.md`。此前 2026-12-24 跨仓栈板识别地图位姿叠层与调试屏第一视角相机：① 软件验证：`jarvis-fork` `JPalletPosePublisher.cpp` 语法检查通过（`g++ -std=c++14 -Wall -Wextra -fsyntax-only`，E0/E1）、`services/core/scripts/pallet_camera_unit_test.py` 3/3 PASS（E1，含 RGB/Depth 大小端解码、Fail-Closed 503/409、归属复位、FlowEngine 节点类型兜底与孤儿回收调度）、`apps/web` `vue-tsc -b` + `vite build` 0 错（E1）、`apps/web/scripts/pallet_unit_test.mjs` 4/4 PASS（E1）、`services/core/scripts/protocol_conformance.py` 26/26 PASS（E2，含扩展项 `(n)` 403/400/409/4401/WS RGB+Depth/多阶段保留/老车端省略）、Playwright `21-pallet-overlay-fpv.spec.ts` + `20-localization-status-auto.spec.ts` 2/2 PASS（E3）；② 六部门（系统架构、车端协议、功能安全、应用工程、产品与验收、质量与发布）完成两轮独立交叉复核（应用工程通过、其余五部门有条件通过，零未关闭 P0/P1；第二轮提示的 `stderr` 并发排空与 `FlowEngine` 节点类型检查两项 P2 已同步关闭并复跑通过）；同步更新 `docs/api-v2.md` 与 `docs/tdd.md`。此前 2026-12-23（三）3D 地图编辑坐标变换（`map2dFromLocalization`）自动触发感知 3D 重载闭环：① 软件验证：`apps/web` `vue-tsc -b` + `vite build` 0 错（E1）、`services/core/scripts/hmi_maps_test.py` 47/47 PASS（E1+E2，新增 U28/U29/L12/L13，含持久化 `inflightSwitchId`/失败保留/离线旧 `switch_id` 防误清/加载中 409 禁写/仅 2D 编辑不中断 3D 定位）、`protocol_conformance.py` 25/25 PASS（E2）、Playwright `19-web-maps-mode.spec.ts` 1/1 PASS（E3，含稍后再说→列表「重载 3D 地图」、编辑器直点「立即重载 3D 地图」、仅 2D 编辑保持 `TRACKING`）；② 四部门（系统架构、车端协议、产品与验收、质量与发布）两轮独立交叉复核完成（架构通过、其余三部门有条件通过，零未关闭 P0/P1）；同步更新 `docs/api-v2.md` 与 `docs/tdd.md`。此前同日 2026-12-23（二）定位状态双端展示与主激光 `laser` 一键自动定位闭环：① 软件验证：`apps/web/scripts/localization_unit_test.mjs` 9/9 PASS（E1）、`apps/web` `vue-tsc -b` + `vite build` 0 错（E1）、`services/core/scripts/auto_localize_test.py` 27/27 PASS（E1+E2，含 120m 大图/对称/走廊/TOCTOU/fail-closed/防假成功）、`hmi_maps_test.py` 42/42 PASS、`protocol_conformance.py` 25/25 PASS（E2）、Playwright `13-hmi-shell` + `19-web-maps-mode` + `20-localization-status-auto` 3/3 PASS（E3，含双端预览→切换候选→确认闭环）；② 六部门（产品与验收、系统架构、车端协议、功能安全、应用工程、质量与发布）两轮独立复核通过（零未关闭 P0/P1）。此前同日 2026-12-23（一）跨仓接入 Traverse 3D 异步热切图服务已完成软件验证及 172.10.25.151 静止态 E5 实车联调（同图重载/跨 3D 图异步来回切换/`save-index`/0 `/jmap` 发布/恢复 `TRACKING` 全部通过） | 外部日志分析未做；分块点云、3D 离线/增量扩建（P1）未实现；2026-12-30 自动标定待验：`jarvis-fork` 目标机 ROS 环境全量 CMake 编译、真车 E5 空载实测（`/api/calibration/reset`、60s 静置倒计时急停/手动/停止 1s 内刹停无复动、`CalFork` 中途停止硬件刹停、底盘/2D/3D SE(2) 外参写盘与 `urobot.service` 重启生效、车载 TTS/Piper 实播）与 RK3588 E6 3D 舞台帧率实测；2026-12-24 栈板叠层与第一视角待验：`jarvis-fork` 目标机重新配置 CMake（纳入 `JPalletPosePublisher.cpp`）并全量编译、E5 真车实测（`use_odom_pose=true` 下 `get_pallet`/`follow_back` 地图叠层与激光轮廓重合及任务后重定位不漂移、真实 `/vzense_camera_node` RGB/Depth 推流与空闲预览/任务中 409 隔离）、E6 RK3588 长跑 CPU/内存与帧率；既有真车 E5 待验：同图 `reload_3d=true` 修改 `map2dFromLocalization` 后真实感知 `/locator_ros/load_map` 重读新变换与视觉重合度实测、151 实车 7 阶段定位状态与 `health_available` 超 1s 变 false、`WAITING_INITIAL_POSE` 下主激光 `laser` 与 `pose` 同源性、真实对称货架/遮挡工况自动定位收敛与防误下发、3D `TRACKING` 评分口径及静止态急停/并发中止；RK3588 E6 待验：百 MB 级 3D 地图 `ImageData` 预览帧率与纯 NumPy EDT 耗时/峰值 RSS；既有 `18-hmi-mapping.spec.ts` `prop-name` 命中 `1号充电桩` 及 `console_test.py` 第 13 项伸叉未等 `forkBusy` 归零竞态待单独排查 | 2026-12-30 |
| V21-4 | 前移车三维模型：开机动画、参数页与向导的避障和激光示意、地图俯视图、建图三维参照 | AI | 0/0 | 进行中 | 开发机浏览器 E3；RK3588 帧率与真车车体中心另计 | 2026-10-22 开发机：`apps/web` typecheck 与 vite build 通过；e2e 07、08、09、10、12 通过。参数页俯视能看到车、避障框和激光扇形，并提示参数车体 660×890 mm、模型 1245×2346 mm。开机动画可见车尾朝镜头沿坡道开出。RTX 4060 上整车加阴影约 8 ms/帧。RK3588 未验证；建图三维里的车没有单独截图 | RK3588 帧率未验；模型错位零件待同事修；车体中心偏移待实车核对 | 2026-10-22 |

## 7. V2.2 车载屏 HMI 扩展线

> 不计入 §1 的 34 项任务，也不计入测试日合计。需求见 `docs/requirements-v2.2-hmi.md`。

| 编号 | 任务 | 负责方 | 测试日（预算/消耗） | 状态 | 准出标准 | 证据链接 | 阻塞原因 | 更新时间 |
|---|---|---|---|---|---|---|---|---|
| V22-1 | 任务流新增 `auto_drive`、`wait` 节点（core、mock、后台编辑器） | AI | 0/0 | 进行中 | Mock 契约与回归通过（E2）；到位判定与一直等待结束语义另计 E5 | 2026-11-16 开发机：`flow_nodes_test.py` 7/7；`protocol_conformance.py` 11/11。真车未验 | 独立部门评审未形成；真车到位与一直等待结束未验 | 2026-11-16 |
| V22-2 | core 车载屏接口：设置、密码、话术覆盖、本机信息、任务记录、临时任务 | AI | 0/0 | 进行中 | `hmi_api_test.py` 与受影响回归通过（E2） | 2026-11-16 开发机：`hmi_api_test.py` 14/14。week3 引擎 6/6；其嵌套 week2 有一项问答失败 | 独立部门评审未形成 | 2026-11-16 |
| V22-3 | 车载屏外壳、主题、顶栏、首页、急停横幅、眨眼待机、执行视图 | AI | 0/0 | 进行中 | 浏览器 E2E 通过（E3）；10 寸实屏与 RK3588 另计 | 2026-12-21 充电展示补「返回首页」：任务运行中也显示并可回首页；`vue-tsc`+`vite build`（E1），Playwright `15-hmi-tasks` 2/2（E3）；车端 dist 已同步并重启 kiosk（E5 待用户目视）。独立部门评审未形成。此前同日执行视图遇 `charing=true` 切充电展示：`vue-tsc` + `vite build`（E1），Playwright `15-hmi-tasks` 用例15b 通过（E3）；独立部门评审未形成。此前 2026-12-02 跨仓故障码与任务失败可视化闭环（叠加四向避障与执行视图增强）：`jarvis-fork` Release 编译通过（`27500560` 全量 `[47/47]` + `6f099191` 目标 `[3/3]`，E1）、`apps/web` typecheck+build 通过（E1）；`faults_unit_test.py` 7/7、`protocol_conformance.py` 17/17、`flow_nodes_test.py` 7/7、`hmi_api_test.py` 14/14、`week3_engine_test.py` 6/7（引擎 1–6 全过）、`week4_voice_flow_test.py` 8/9（断网续跑/急停退现场/快照恢复全过）（E2）；Playwright `06/08/13/14/15/16/17/19` 8/8 全绿（含 `19-hmi-faults.spec.ts`）、7 张 `1280×800` 明暗实屏截图目视复核通过（E3）；五部门二次独立复核全部「有条件通过」（无未关闭 P0/P1） | 10 寸实屏与 RK3588 未验（E6）；真车物理急停/故障码/复位键/声道仲裁未验（E5）；`jarvis-fork` 改动须从 `xbl/r1500/cognition-pick-place-sim`（`27500560`+`6f099191`）合入目标部署分支；云端 LLM Key HTTP 402 待恢复后补跑 `week2`/`week4` 云端项 | 2026-12-21 |
| V22-4 | 车载屏任务：快速下发、任务清单、自定义任务、任务记录、返回待机点/充电桩 | AI | 0/0 | 进行中 | 浏览器 E2E 通过（E3）；真车任务另计 E5 | 2026-12-02：任务失败归因落盘 `history.jsonl` + 任务记录页展开排查建议；`15-hmi-tasks.spec.ts` 与 `19-hmi-faults.spec.ts` 通过（E3）；五部门二次独立复核「有条件通过」 | 真车任务与 E5 失败归因实测未验 | 2026-12-02 |
| V22-5 | 车载屏语音浮层与手动操作 | AI | 0/0 | 进行中 | 浏览器 E2E 通过（E3） | 2026-11-16 开发机：e2e 16 通过；e2e 04、08 通过。e2e 03 文本指令未通过 | 独立部门评审未形成 | 2026-11-16 |
| V22-6 | 车载屏设置与只读诊断 | AI | 0/0 | 进行中 | 浏览器 E2E 通过（E3） | 2026-12-02：诊断页新增当前活跃故障/未复位任务错/最近失败任务卡片与抽屉联动；`17-hmi-settings.spec.ts` 与 `19-hmi-faults.spec.ts` 通过（E3）；五部门二次独立复核「有条件通过」 | 10 寸实屏与 E5 真车数据未验 | 2026-12-02 |
| V22-7 | 地图建图与编辑触屏化 | AI | 0/0 | 进行中 | 浏览器 E2E 通过（E3）；实屏手势另计 | 2026-12-03 跨仓车端地图管理、缓存热刷新与触屏编辑器 1~3 层改造：`jarvis-fork` 第二轮主改动 Release 编译通过（`[100%] Built target jarvis-g`，E1；第三轮 `JActSecure.cpp` 与 `JInfoArea.h/cpp` 两处 P2 安全补强按用户指示留待用户自行编译）、`apps/web` `vue-tsc -b` 0 错 + `vite build` 通过（E1）、`apps/web/scripts/editor_unit_test.mjs` 7/7 PASS（含 `umcl-map3.json` UMCL-v3 无损回写、2000mm 笔刷不爆栈、90° 刚体变换与真车 280,068 点 `weiron.json` 374.6ms 零丢点，E1）；`hmi_maps_test.py` 23/23 PASS、`hmi_api_test.py` 14/14 PASS、`protocol_conformance.py` 17/17 PASS、`mapping_proxy_test.py` 7/7 PASS（E2）；Playwright `18-hmi-mapping`/`13-hmi-shell`/`15-hmi-tasks`/`17-hmi-settings` 4/4 全绿（含悬浮抽屉零漂移、UMCL-v3 无损、跨页同步至首页/快捷任务 `HmiMiniMap`/本机信息、缩略图版本刷新与 1280×800 亮暗零溢出，E3）；六部门（系统架构、车端协议、功能安全、产品与验收、应用工程、质量与发布）多轮独立复核全部「有条件通过」（无未关闭 P0/P1） | `jarvis-fork` 增量补强待用户自行编译；真车 E5（`/api/control/map` 热重载与 ROS `/jmap` 重定位、安全区/激光缩窄实效、运动/调度/认知锁拦截）未验；RK3588 E6（10 寸实屏触控与 28 万~108 万点帧率/Chromium 版本）未验；`11-mapping.spec.ts`（本机 19010 非演示实例）与 `week2_regression.py`（无云端 LLM key）本轮跳过 | 2026-12-03 |
| V22-8 | 文档与收口 | AI | 0/0 | 进行中 | 文档同步、部门结论齐全 | 2026-12-03：已同步 `docs/requirements-v2.2-hmi.md`、`docs/api-v2.md`、`docs/tdd.md`、`docs/project-ledger.md`；六部门（系统架构、车端协议、功能安全、产品与验收、应用工程、质量与发布）完成本轮跨仓地图管理与热重载独立会签并全部给出「有条件通过」 | V2.2 全线 E5 真车与 E6 RK3588 验收尚未执行，不能整体收口 | 2026-12-03 |
