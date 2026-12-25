---
name: voice-audit-review
description: 当用户说「复盘车端语音」（可附带日期，如「复盘车端语音 2026-12-26」「复盘昨天车端语音」）或要求分析车端语音测试日志时触发。通过 SSH 只读拉取测试车 /home/ucore/easyfork/services/core/data/voice_audit/ 下的 JSONL 诊断日志，分析 ASR、规则路由、LLM 理解与丢弃意图、点位工艺编排及用户取消样本，并输出可落地的优化建议清单。
---

# 车端语音测试复盘（只读诊断 Skill）

## 触发术语

- 约定术语：**「复盘车端语音」**（支持附带日期，如「复盘车端语音 2026-12-26」「复盘昨天车端语音」；未指定日期时默认取车端最新一天的 `.jsonl` 文件）。
- 同样适用于用户明确要求“进车里看语音日志 / 分析车端语音测试结果”。

## 安全红线（L0 只读）

- 全程**严格只读**：禁止修改车端 `/home/ucore/easyfork` 下的任何代码、配置或日志，禁止重启车端服务，禁止下发任何车辆控制指令，禁止在车端遗留任何临时文件。
- 连接测试车前，必须先读取仓库内已 gitignore 的 `.agents/rules/vehicle-test.local.md` 获取 SSH 地址、用户名、密码与连接方式。
- SSH 需要网络访问，如沙盒阻断再按终端沙盒规则申请单条只读 SSH/SCP 命令放行；数据处理与报告生成一律在本地沙盒内完成。
- 诊断报告输出后，**未经用户明确批准不得直接修改仓库代码**。

## 标准执行步骤

1. **读取连接信息**：读取 `.agents/rules/vehicle-test.local.md`。
2. **定位并只读拉取车端日志**：
   - 查看车端 `/home/ucore/easyfork/services/core/data/voice_audit/` 目录下的 `*.jsonl` 文件列表。
   - 按用户指定日期（默认最新一天）将目标 `.jsonl` 文件拉取到当前会话的本地 scratch 目录（如 `<appDataDir>/brain/<conversation-id>/scratch/voice_audit_<date>.jsonl`），绝不写入仓库工作区。
   - 若车端目录为空或尚无当日日志，明确告知用户并检查是否尚未同步最新代码到车端。
3. **运行离线分析并深度审阅原始样本**：
   - 在本地沙盒运行：
     ```bash
     cd /home/xbl/forkAI/services/core && .venv/bin/python scripts/voice_audit_report.py --file <本地拉取的jsonl路径>
     ```
   - 结合原始 `.jsonl` 逐条检查所有重点样本：
     - `asr.error` 非空或明显的同音错字；
     - `nlu.via` 为 `llm_fail` / `llm_empty`，或规则误吞复合句；
     - `nlu.droppedIntents` 非空（LLM 发明意图或漏必填槽位）；
     - `result.succeed == false` 或 `result.errorCode` 非空（点位未配置、别名缺失、量程超限、流程未找到等）；
     - `userDecision == "cancelled"`（回溯 `replyToTraceId` / `replyToText` / `replyToUtterance`，重点判断为何测试人员取消）。
4. **按固定结构输出复盘报告**

## 输出模板

1. **测试总览**：日期、总指令数、ASR 失败/纠偏数、规则 vs LLM 命中分布、ASR/LLM P50 & P95 耗时、执行报错数、确认/取消次数。
2. **问题归类与典型样本**（仅列出实际存在问题的类别，引用真实原句、`rawContent` 与播报结果）：
   - **ASR 识别与同音纠偏**（对应 `services/core/app/nlu/rules.py` `ASR_CORRECTIONS`）
   - **规则路由 / 贪婪防吞噬**（对应 `rules.py` / `router.py`）
   - **LLM 理解、拆分与槽位质量**（对应 `prompts.py` / `router.py`）
   - **点位别名 / 工艺配置 / 编排与安全拦截**（对应 `point_profiles.py` / `executor.py`）
   - **用户取消样本逐条回溯**
3. **优化建议清单（按优先级 P0/P1/P2 排序）**：写明具体待改文件与方案，询问用户确认要落地哪些项后再动手实施。
