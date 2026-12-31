#!/usr/bin/env python3
"""混合 NLU 直测：规则快路径 + 云端 LLM。

- 规则快路径：短指令不应经过 LLM（打印 via=rule）
- 否定/复合/残余实词：交 LLM；打印 LLM 原始输出与最终意图
- 人工评估项：否定句不得含被否动作；空列表；单位毫米

前置：FORKAI_TTS_API_KEY（SiliconFlow）与所选 LLM；官方 DeepSeek 项另需 FORKAI_DEEPSEEK_API_KEY。

用法（services/core 目录下）：
    .venv/bin/python scripts/nlu_llm_test.py
"""
import asyncio
import sys
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.config import load_config  # noqa: E402
from app.help_center import answer_help_question  # noqa: E402
from app.nlu.llm import LLMClient  # noqa: E402
from app.nlu.router import parse_intent, rule_route  # noqa: E402

RULE_CASES = ["前进", "停止", "加速", "升到150毫米", "去A区"]
LLM_CASES = [
    "升到2米然后去A区",
    "先回充再空闲",
    "把货叉放下去充电",
    "往左挪一点再前进",
    "后退不要前进",
    "不要前进",
    "今天电量怎么样还能干活吗",
    "原地旋转90度，再从P1点去P4点",
    "回到待机点",
    "去p4点取货并运回p1",
    "去p4点盲叉取货",
    "前往p1点取货，取完货之后送到p2点，再回到待机点",
    "从一号厂区A库位拿料",
    "先帮我从一号厂区的A库位拿料，再帮我去二号厂区的B库位拿料",
    "你是傻冒吗",
    "今天天气怎么样",
    "99乘99等于多少",
    "你想不想去旅游",
    "你充电费贵不贵",
    "你怎么这么慢",
    "你昨天是不是出故障了",
    "嗯那个",
    "啊这",
    "哦豁",
    "这箱货贴完标签了吗",
    "我先往前走两步看看",
    "我待会儿去p1拿个扳手",
    "你平时能举多高啊",
    "在不在充电",
    "现在充着电没",
    "第一次用这台车怎么开始",
    "怎么让你去p4取货",
    "去哪建图",
    "怎么自动标定",
    "手机怎么连接后台调试屏",
    "怎么解除急停",
    "急停后怎么恢复",
    "这台叉车有什么功能",
    "盲叉和栈板识别有什么区别",
    "能不能一句话让你做多个任务",
    "确认超时了会怎么样",
    "任务流运行中电量低了会怎样",
    "怎么查电量和当前定位",
    "后台调试屏有哪些功能",
]

# 模拟地图与已保存任务流上下文（供待机点/站点/任务流对齐测试）
MAP_CONTEXT = {
    "points": ["p1", "p2", "p4", "A区", "待机点"],
    "docks": ["1号充电桩"],
    "standby_point": "待机点",
    "flows": ["去一号厂区的A库位拿料", "去二号厂区的B库位拿料"],
}

# 期望（对照打印；云端大模型仍建议人工扫一眼）
# 升到2米：LLM 应出 n=2000，事后夹紧到 fork.max_pos（默认 210）
EXPECTED = {
    "升到2米然后去A区": [("FORK_LIFT_TO", {"n": 210}), ("GOTO_GOAL", {"goal": "A区"})],
    "先回充再空闲": [("TASK_CHARGE", {}), ("IDLE", {})],
    "把货叉放下去充电": [("FORK_LIFT_DOWN", {}), ("TASK_CHARGE", {})],
    "往左挪一点再前进": [("TURN_LEFT", {}), ("MOVE_FWD", {})],
    "后退不要前进": [("MOVE_BACK", {})],
    "不要前进": [],
    "今天电量怎么样还能干活吗": [("QUERY_BATTERY", {})],
    "原地旋转90度，再从P1点去P4点": [
        ("TASK_HEAD", {"angle": 90}),
        ("TASK_FOLLOW_BACK", {"start_name": "p1", "target_name": "p4"}),
    ],
    "回到待机点": [("GOTO_GOAL", {"goal": "待机点"})],
    "去p4点取货并运回p1": [
        ("PICK_AT", {"goal": "p4"}),
        ("PLACE_AT", {"goal": "p1"}),
    ],
    "去p4点盲叉取货": [
        ("PICK_AT", {"goal": "p4", "mode": "blind"}),
    ],
    "前往p1点取货，取完货之后送到p2点，再回到待机点": [
        ("PICK_AT", {"goal": "p1"}),
        ("PLACE_AT", {"goal": "p2"}),
        ("GOTO_GOAL", {"goal": "待机点"}),
    ],
    "从一号厂区A库位拿料": [
        ("FLOW_START", {"name": "去一号厂区的A库位拿料"}),
    ],
    "先帮我从一号厂区的A库位拿料，再帮我去二号厂区的B库位拿料": [
        ("FLOW_START", {"name": "去一号厂区的A库位拿料"}),
        ("FLOW_START", {"name": "去二号厂区的B库位拿料"}),
    ],
    "你是傻冒吗": [],
    "今天天气怎么样": [],
    "99乘99等于多少": [],
    "你想不想去旅游": [],
    "你充电费贵不贵": [],
    "你怎么这么慢": [],
    "你昨天是不是出故障了": [],
    "嗯那个": [],
    "啊这": [],
    "哦豁": [],
    "这箱货贴完标签了吗": [],
    "我先往前走两步看看": [],
    "我待会儿去p1拿个扳手": [],
    "你平时能举多高啊": [],
    "在不在充电": [("QUERY_CHARGE_DURATION", {})],
    "现在充着电没": [("QUERY_CHARGE_DURATION", {})],
    "第一次用这台车怎么开始": [("QUERY_HELP", None)],
    "怎么让你去p4取货": [("QUERY_HELP", None)],
    "去哪建图": [("QUERY_HELP", None)],
    "怎么自动标定": [("QUERY_HELP", None)],
    "手机怎么连接后台调试屏": [("QUERY_HELP", None)],
    "怎么解除急停": [("QUERY_HELP", None)],
    "急停后怎么恢复": [("QUERY_HELP", None)],
    "这台叉车有什么功能": [("QUERY_HELP", None)],
    "盲叉和栈板识别有什么区别": [("QUERY_HELP", None)],
    "能不能一句话让你做多个任务": [("QUERY_HELP", None)],
    "确认超时了会怎么样": [("QUERY_HELP", None)],
    "任务流运行中电量低了会怎样": [("QUERY_HELP", None)],
    "怎么查电量和当前定位": [("QUERY_HELP", None)],
    "后台调试屏有哪些功能": [("QUERY_HELP", None)],
}

# 期望触发闲聊回复（via=llm_chitchat 且 chitchatReply 非空）与严格静默（via=llm_empty）的用例
CHITCHAT_EXPECT_REPLY = {
    "你是傻冒吗",
    "今天天气怎么样",
    "99乘99等于多少",
    "你想不想去旅游",
    "你充电费贵不贵",
    "你怎么这么慢",
    "你昨天是不是出故障了",
    "你平时能举多高啊",
}
CHITCHAT_EXPECT_SILENT = {
    "不要前进",
    "嗯那个",
    "啊这",
    "哦豁",
    "这箱货贴完标签了吗",
    "我先往前走两步看看",
    "我待会儿去p1拿个扳手",
}


async def llm_raw(llm: LLMClient, text: str, map_context: dict | None = None) -> str:
    """直调当前配置的云端模型拿原始输出。"""
    raw = await llm.raw_content(text, map_context=map_context)
    return raw if raw is not None else "<请求失败或未配置 key>"


async def main() -> int:
    cfg = load_config()
    llm = LLMClient(cfg)

    print("==== 规则快路径（不应经过 LLM）====")
    for text in RULE_CASES:
        via, _ = rule_route(text, cfg)
        intents = await parse_intent(text, llm, cfg)
        got = [(i["name"], i["slots"]) for i in intents]
        print(f"  {text!r:14} via={via:8} → {got}")

    print("==== 需 LLM（否定/复合/残余）人工评估：被否动作不得出现 ====")
    for text in LLM_CASES:
        via, _ = rule_route(text, cfg)
        raw = ""
        if via != "rule":
            try:
                raw = await llm_raw(llm, text, map_context=MAP_CONTEXT)
            except Exception as e:
                raw = f"<请求失败: {e}>"
        meta: dict = {}
        intents = await parse_intent(text, llm, cfg, meta=meta, map_context=MAP_CONTEXT)
        got = [(i["name"], i["slots"]) for i in intents]
        exp = EXPECTED.get(text)
        if exp is not None and len(exp) == len(got):
            ok = all(
                g_name == e_name and (e_slots is None or g_slots == e_slots)
                for (g_name, g_slots), (e_name, e_slots) in zip(got, exp)
            )
        else:
            ok = False
        extra = ""
        if text in CHITCHAT_EXPECT_REPLY:
            reply = meta.get("chitchatReply") or ""
            ok = ok and meta.get("via") == "llm_chitchat" and bool(reply)
            extra = f" via={meta.get('via')} reply={reply!r}"
        elif text in CHITCHAT_EXPECT_SILENT:
            ok = ok and meta.get("via") == "llm_empty" and not meta.get("chitchatReply")
            extra = f" via={meta.get('via')} reply={meta.get('chitchatReply')!r}"
        mark = "✓" if ok else "✗"
        print(f"  {text!r} via={via}")
        print(f"    LLM原始输出: {raw.strip()[:200]!r}")
        print(f"    最终意图: {got}  期望: {exp}{extra}  {mark}")

    print("==== 使用帮助精答直测（本地手册召回 + 实时状态 + LLM 双模态输出）====")
    live_ctx = {
        "wakeWords": ["你好玖物", "玖物玖物"],
        "stopWords": ["停止", "急停", "停下"],
        "siteUnlocked": False,
        "manualMode": True,
        "battery": 95,
        "pointsCount": 4,
        "samplePoints": ["p1", "p2", "p4", "待机点"],
        "flowsCount": 2,
        "sampleFlows": ["去一号厂区的A库位拿料", "去二号厂区的B库位拿料"],
    }
    for q, topic in [
        ("第一次用这台车怎么开始", "快速上手"),
        ("去哪建图", "建图"),
        ("怎么自动标定", "标定"),
        ("默认待机点在哪设置", "待机点设置"),
        ("车载屏密码忘了怎么重置", "忘记密码"),
    ]:
        ans = await answer_help_question(q, topic, cfg=cfg, llm=llm, live_ctx=live_ctx)
        print(f"  Q: {q!r} cards={ans['card_ids']} used_llm={ans['used_llm']}")
        print(f"    TTS({len(ans['tts'])}字): {ans['tts']}")
        print(f"    屏幕详卡: {ans['detail']}")

    print("==== 具身实时感知 + 多轮记忆接梗 + 尾轮自然告别直测 ====")
    emb_ctx = {
        "embodied": {
            "timeStr": "2026-12-31 星期四 上午11:30",
            "battery": 22,
            "charging": False,
            "mode": "空闲待命",
            "loaded": False,
            "alarm": "正常",
            "todayTotal": 12,
            "todaySucceeded": 12,
        },
        "history": [],
        "closing": False,
    }
    for label, text_q, cctx in [
        ("具身报时", "现在几点了", emb_ctx),
        ("具身低电饿不饿", "你饿不饿", emb_ctx),
        ("具身今日趟数", "今天忙不忙", emb_ctx),
        (
            "多轮接梗再来一个",
            "再来一个",
            {
                **emb_ctx,
                "history": [{"user": "讲个冷笑话听听", "assistant": "叉车最怕冷笑话，一冷就只想原地待机。"}],
            },
        ),
        (
            "多轮防复读",
            "你是傻冒吗",
            {
                **emb_ctx,
                "history": [{"user": "你是傻冒吗", "assistant": "傻冒谈不上，偶尔耳背而已，真派活可不含糊。"}],
            },
        ),
        ("尾轮自然告别", "中午吃什么好", {**emb_ctx, "closing": True}),
        ("情绪安慰不硬塞电量", "今天运气怎么这么背", emb_ctx),
    ]:
        m_emb: dict = {}
        its_emb = await parse_intent(
            text_q, llm, cfg, meta=m_emb, map_context=MAP_CONTEXT, chitchat_context=cctx
        )
        print(
            f"  [{label}] {text_q!r} -> via={m_emb.get('via')} intents={[i['name'] for i in its_emb]} "
            f"reply={m_emb.get('chitchatReply')!r}"
        )

    await llm.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
