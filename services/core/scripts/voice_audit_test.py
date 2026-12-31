#!/usr/bin/env python3
"""语音诊断审计日志、LLM 原始输出/丢弃意图捕获、确认取消关联与导出 API 单元测试（全离线）。

用法（在 services/core 目录下）：
    .venv/bin/python scripts/voice_audit_test.py
"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.api import routes_voice  # noqa: E402
from app.config import load_config, now_ms  # noqa: E402
from app.events import EventBus  # noqa: E402
from app.executor import IntentExecutor  # noqa: E402
from app.jarvis.client import JarvisClient  # noqa: E402
from app.nlu.router import parse_intent  # noqa: E402
from app.session.manager import SessionManager  # noqa: E402
from app.taskflow.engine import FlowEngine  # noqa: E402
from app.taskflow.store import FlowStore  # noqa: E402
from app.voice_audit import VoiceAuditLog  # noqa: E402
from scripts.voice_audit_report import format_report  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    print(f"[voice-audit] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


class _FakeLLM:
    def __init__(self, reply, raw_content: str, chitchat_reply: str = ""):
        self._reply = reply
        self._raw = raw_content
        self._chitchat_reply = chitchat_reply
        self.last_chitchat_context: dict | None = None

    async def extract_detailed(
        self,
        text: str,
        map_context: dict | None = None,
        chitchat_context: dict | None = None,
    ):
        self.last_chitchat_context = chitchat_context
        return self._reply, {
            "model": "fake-deepseek",
            "ms": 123,
            "error": None,
            "finish": "stop",
            "thinking": False,
            "reply": self._chitchat_reply,
            "contentPreview": self._raw[:200],
            "rawContent": self._raw,
            "reasoningPreview": "",
        }


class _FakeJarvis:
    def __init__(self):
        self._state_cache = {"map_name": "warehouse.json"}
        self.charing = False
        self.battery = 90
        self._charging_since_ms: int | None = None

    def observe_charging_state(self, state: dict | None) -> None:
        if not isinstance(state, dict) or "charing" not in state:
            return
        if bool(state.get("charing")):
            if self._charging_since_ms is None:
                self._charging_since_ms = now_ms()
        else:
            self._charging_since_ms = None

    def charging_duration_ms(self, state: dict | None = None) -> int | None:
        if isinstance(state, dict):
            self.observe_charging_state(state)
        if self._charging_since_ms is None:
            return None
        return max(0, now_ms() - self._charging_since_ms)

    async def path_point_names(self):
        return ["p1", "p4"]

    async def dock_names(self):
        return ["1号充电桩"]

    async def get_state(self):
        st = {
            "battery": self.battery,
            "charing": self.charing,
            "alarm": "normal",
            "mode": "ModeCharge" if self.charing else "Idle",
            "map_name": "warehouse.json",
            "pose": "0,0,0",
            "fork_info": {"fork_height": 90, "fork_down": 75, "fork_up": 210, "fork_cur_dis": 0, "auto_mode": True},
            "current_routes": {"routes": "TEMP_DEFAULT", "status": "running"},
        }
        self.observe_charging_state(st)
        return st

    async def control(self, action, payload=None):
        return {"succeed": True}


class _FakeWatchdog:
    speed = 500
    rot_mag = 50

    async def stop(self, *_a, **_k):
        pass

    async def drive(self, *_a, **_k):
        pass


async def _test_router_dropped_capture() -> None:
    raw_json = json.dumps(
        {
            "intents": [
                {"intent": "GOTO_GOAL", "slots": {"goal": "p1"}},
                {"intent": "INVENTED_INTENT", "slots": {}},
                {"intent": "FORK_LIFT_TO", "slots": {}},  # 缺必填槽位 n
            ]
        },
        ensure_ascii=False,
    )
    llm = _FakeLLM(
        [
            {"intent": "GOTO_GOAL", "slots": {"goal": "p1"}},
            {"intent": "INVENTED_INTENT", "slots": {}},
            {"intent": "FORK_LIFT_TO", "slots": {}},
        ],
        raw_json,
    )
    meta: dict = {}
    intents = await parse_intent("去p1然后做点别的", llm, {"nlu": {"rules_enabled": True, "max_intents": 5}}, meta=meta)
    dropped = meta.get("droppedIntents") or []
    check(
        "1.router捕获完整rawContent与被丢弃意图明细",
        len(intents) == 1
        and meta.get("rawContent") == raw_json
        and len(dropped) == 2
        and dropped[0]["reason"] == "unknown_intent"
        and dropped[1]["reason"] == "invalid_slots",
        f"dropped={dropped}",
    )

    # 1b. 规则命中 GOTO_GOAL / FLOW_START 但上下文查无目标时自动回退 LLM 纠偏；LLM 无结果时保留原规则报错
    rescue_llm = _FakeLLM(
        [{"intent": "GOTO_GOAL", "slots": {"goal": "p4"}}],
        '{"intents":[{"intent":"GOTO_GOAL","slots":{"goal":"p4"}}]}',
    )
    meta_fb: dict = {}
    rescued = await parse_intent(
        "前往四号库为",
        rescue_llm,
        {"nlu": {"rules_enabled": True, "max_intents": 5}},
        meta=meta_fb,
        map_context={"points": ["p1", "p4"], "point_aliases": {"p4": ["四号库位"]}},
    )
    empty_llm = _FakeLLM([], '{"intents":[]}')
    meta_miss: dict = {}
    fallback_keep = await parse_intent(
        "前往火星点",
        empty_llm,
        {"nlu": {"rules_enabled": True, "max_intents": 5}},
        meta=meta_miss,
        map_context={"points": ["p1", "p4"]},
    )
    check(
        "1b.规则查无点位自动回退LLM纠偏+LLM为空时保留原规则报错",
        rescued == [{"name": "GOTO_GOAL", "slots": {"goal": "p4"}, "raw_text": "前往四号库为"}]
        and meta_fb.get("via") == "llm"
        and meta_fb.get("ruleFallbackReason") == "point_not_found"
        and len(fallback_keep) == 1
        and fallback_keep[0]["name"] == "GOTO_GOAL"
        and meta_miss.get("ruleFallbackMiss") is True,
        f"rescued={rescued} fb={meta_fb} keep={fallback_keep}",
    )


def main() -> int:
    asyncio.run(_test_router_dropped_capture())

    with tempfile.TemporaryDirectory(prefix="forkai-audit-test-") as td:
        root = Path(td)
        cfg = load_config()
        cfg["tts"]["cloud"]["enabled"] = False
        cfg["voice_audit"] = {"enabled": True, "dir": str(root / "audit")}
        sessions = SessionManager(cfg)
        bus = EventBus()
        jarvis = _FakeJarvis()
        wd = _FakeWatchdog()
        flow_store = FlowStore(root / "flows")
        flow_engine = FlowEngine(cfg, flow_store, jarvis, bus)
        executor = IntentExecutor(cfg, sessions, jarvis, wd)
        executor.set_flow_engine(flow_engine)
        executor.set_flow_store(flow_store)
        audit = VoiceAuditLog(cfg=cfg)

        llm = _FakeLLM(
            [
                {"intent": "GOTO_GOAL", "slots": {"goal": "p1"}},
                {"intent": "GOTO_GOAL", "slots": {"goal": "p4"}},
            ],
            '{"intents":[{"intent":"GOTO_GOAL","slots":{"goal":"p1"}},{"intent":"GOTO_GOAL","slots":{"goal":"p4"}}]}',
        )

        app = FastAPI()
        app.include_router(routes_voice.router)
        app.state.cfg = cfg
        app.state.sessions = sessions
        app.state.bus = bus
        app.state.jarvis = jarvis
        app.state.executor = executor
        app.state.llm = llm
        app.state.flow_store = flow_store
        app.state.flow_engine = flow_engine
        app.state.voice_audit = audit

        pair = sessions.pair_local()
        cid = pair["clientId"]
        sessions.unlock_site(cid, force=True, bypass_code=True)
        headers = {"Authorization": f"Bearer {pair['pairToken']}"}
        client = TestClient(app)

        # 2. 发送复合指令（进入 awaiting）→ 下一轮说「取消」，验证关联 userDecision="cancelled" 与 replyToText
        r1 = client.post("/api/voice/text", headers=headers, json={"text": "去p1然后去p4"})
        r2 = client.post("/api/voice/text", headers=headers, json={"text": "取消"})
        check(
            "2.复合指令挂起确认后取消执行成功",
            r1.status_code == 200 and r2.status_code == 200,
            f"u1={r1.json().get('utterance')!r} u2={r2.json().get('utterance')!r}",
        )

        # 3. 查询 /api/voice/audit 与 onlyProblems=true
        qa = client.get("/api/voice/audit", headers=headers)
        qa_data = qa.json()
        qp = client.get("/api/voice/audit?onlyProblems=true", headers=headers).json()
        cancel_item = next((it for it in qa_data.get("items", []) if it.get("userDecision") == "cancelled"), None)
        plan_item = next((it for it in qa_data.get("items", []) if it.get("rawInput") == "去p1然后去p4"), None)
        check(
            "3.审计日志落盘完整（含LLM原文/planNodes/取消关联）",
            qa.status_code == 200
            and qa_data.get("total") == 2
            and qa_data["summary"]["cancelled"] == 1
            and plan_item is not None
            and "GOTO_GOAL" in (plan_item["nlu"].get("rawContent") or "")
            and plan_item["plan"]["nodeCount"] == 2
            and cancel_item is not None
            and cancel_item.get("replyToText") == "去p1然后去p4"
            and qp.get("matched") == 1,
            f"summary={qa_data.get('summary')} cancel={cancel_item}",
        )

        # 4. 导出 JSONL 接口与离线分析报告脚本
        exp = client.get("/api/voice/audit/export", headers=headers)
        exp_lines = [ln for ln in exp.text.splitlines() if ln.strip()]
        report = format_report([json.loads(ln) for ln in exp_lines], "test.jsonl")
        check(
            "4.导出JSONL接口与离线报告生成正常",
            exp.status_code == 200
            and len(exp_lines) == 2
            and "用户取消" in report
            and "去p1然后去p4" in report,
        )

        # 5. PTT 非否定 llm_empty 给出「没听懂，请换个说法」轻提示；否定句与 cabin 保持静默
        app.state.llm = _FakeLLM([], '{"intents":[]}')
        r_ptt_empty = client.post("/api/voice/text", headers=headers, json={"text": "你跑一下", "channel": "ptt"}).json()
        r_ptt_neg = client.post("/api/voice/text", headers=headers, json={"text": "不要前进", "channel": "ptt"}).json()
        r_cabin_empty = client.post("/api/voice/text", headers=headers, json={"text": "你跑一下", "channel": "cabin"}).json()
        check(
            "5.PTT非否定空意图轻提示+否定句与cabin静默",
            r_ptt_empty.get("succeed") is False
            and r_ptt_empty.get("errorCode") == "ununderstood"
            and "没听懂" in (r_ptt_empty.get("utterance") or "")
            and r_ptt_neg.get("succeed") is True
            and r_ptt_neg.get("utterance") == ""
            and r_cabin_empty.get("succeed") is True
            and r_cabin_empty.get("utterance") == "",
            f"ptt={r_ptt_empty.get('utterance')!r} neg={r_ptt_neg.get('utterance')!r} cabin={r_cabin_empty.get('utterance')!r}",
        )

        # 6. 确认超时（>30s）后说「确认」应回 timeout_cancel 而非 unknown_cmd
        app.state.llm = _FakeLLM(
            [
                {"intent": "GOTO_GOAL", "slots": {"goal": "p1"}},
                {"intent": "GOTO_GOAL", "slots": {"goal": "p4"}},
            ],
            '{"intents":[{"intent":"GOTO_GOAL","slots":{"goal":"p1"}},{"intent":"GOTO_GOAL","slots":{"goal":"p4"}}]}',
        )
        r_plan2 = client.post("/api/voice/text", headers=headers, json={"text": "去p1然后去p4"}).json()
        assert cid in executor._dialogue._sessions
        executor._dialogue._sessions[cid]["activity"] -= 35_000
        r_late_confirm = client.post("/api/voice/text", headers=headers, json={"text": "确认"}).json()
        check(
            "6.确认超时(30s)后说确认回timeout_cancel而非未识别指令",
            "确认执行" in (r_plan2.get("utterance") or "")
            and r_late_confirm.get("succeed") is False
            and r_late_confirm.get("errorCode") == "timeout"
            and "已超时" in (r_late_confirm.get("utterance") or ""),
            f"late={r_late_confirm.get('errorCode')} u={r_late_confirm.get('utterance')!r}",
        )

        # 7. 规则上下文回退字段 ruleFallbackReason / ruleFallbackMiss 写入审计日志
        app.state.llm = _FakeLLM([], '{"intents":[]}')
        client.post("/api/voice/text", headers=headers, json={"text": "去未知点99"})
        qa_fb = client.get("/api/voice/audit", headers=headers).json()
        fb_item = next((it for it in qa_fb.get("items", []) if it.get("rawInput") == "去未知点99"), None)
        check(
            "7.审计日志完整落盘ruleFallbackReason与ruleFallbackMiss",
            fb_item is not None
            and fb_item["nlu"].get("ruleFallbackReason") == "point_not_found"
            and fb_item["nlu"].get("ruleFallbackMiss") is True,
            f"nlu={fb_item.get('nlu') if fb_item else None}",
        )

        # 8. 充电态时间戳追踪与 QUERY_CHARGE_DURATION 问答 + 「不要控制权」释放现场锁
        jc = JarvisClient(cfg)
        jc.observe_charging_state({"charing": False})
        d0 = jc.charging_duration_ms()
        jc.observe_charging_state({"charing": True})
        jc._charging_since_ms = now_ms() - 135_000
        d1 = jc.charging_duration_ms()
        jc.observe_charging_state({"charing": False})
        d2 = jc.charging_duration_ms()

        jarvis.charing = False
        r_chg_off = client.post("/api/voice/text", headers=headers, json={"text": "充电多长时间了？"}).json()
        jarvis.charing = True
        jarvis._charging_since_ms = now_ms() - 135_000
        r_chg_on = client.post("/api/voice/text", headers=headers, json={"text": "充电多长时间了？"}).json()
        r_rel = client.post("/api/voice/text", headers=headers, json={"text": "不要控制权。"}).json()
        check(
            "8.充电时长追踪(未充/2分钟/退出清零)+不要控制权释放现场锁",
            d0 is None
            and d1 is not None and d1 >= 130_000
            and d2 is None
            and r_chg_off.get("succeed") is True
            and "未在充电" in (r_chg_off.get("utterance") or "")
            and r_chg_on.get("succeed") is True
            and "已充电2分钟" in (r_chg_on.get("utterance") or "")
            and "百分之90" in (r_chg_on.get("utterance") or "")
            and r_rel.get("succeed") is True
            and "已释放控制权" in (r_rel.get("utterance") or "")
            and not sessions.has_site(cid),
            f"off={r_chg_off.get('utterance')!r} on={r_chg_on.get('utterance')!r} rel={r_rel.get('utterance')!r}",
        )

        # 9. 闲聊只读回复（cabin/ptt 播报、否定动作屏蔽、开关关闭静默、待确认期间保护与连续 2 次闲聊退回待命）
        from app.nlu.llm import LLMClient, sanitize_chitchat_reply

        cleaned = sanitize_chitchat_reply('**“我可不傻🤖”**\n专心干活中')
        llm_parser = LLMClient(cfg)
        p_chat, r_chat = llm_parser._parse_payload(
            '{"intents":[],"reply":"我可不傻，专心干活的智能叉车了解一下，要去哪取货？"}'
        )
        p_mix, r_mix = llm_parser._parse_payload(
            '{"intents":[{"intent":"MOVE_FWD","slots":{}}],"reply":"不应生效"}'
        )
        app.state.llm = _FakeLLM(
            [],
            '{"intents":[],"reply":"我可不傻，专心干活的智能叉车了解一下，要去哪取货？"}',
            chitchat_reply="我可不傻，专心干活的智能叉车了解一下，要去哪取货？",
        )
        r_chat_cabin = client.post(
            "/api/voice/text", headers=headers, json={"text": "你是傻冒吗？", "channel": "cabin"}
        ).json()
        r_chat_neg_q = client.post(
            "/api/voice/text", headers=headers, json={"text": "你是不是傻？", "channel": "cabin"}
        ).json()
        r_chat_polar_goto = client.post(
            "/api/voice/text", headers=headers, json={"text": "你想不想去旅游", "channel": "cabin"}
        ).json()
        r_chat_polar_chg = client.post(
            "/api/voice/text", headers=headers, json={"text": "你充电费贵不贵", "channel": "cabin"}
        ).json()
        r_chat_neg_query = client.post(
            "/api/voice/text", headers=headers, json={"text": "别查了随便告诉我个电量吧", "channel": "cabin"}
        ).json()
        r_chat_neg_cmd = client.post(
            "/api/voice/text", headers=headers, json={"text": "不要前进", "channel": "cabin"}
        ).json()
        r_chat_neg_goto = client.post(
            "/api/voice/text", headers=headers, json={"text": "算了别去p1了", "channel": "cabin"}
        ).json()
        cfg["nlu"]["chitchat_enabled"] = False
        r_chat_off = client.post(
            "/api/voice/text", headers=headers, json={"text": "你是傻冒吗？", "channel": "cabin"}
        ).json()
        cfg["nlu"]["chitchat_enabled"] = True

        # 待确认期间插入闲聊：保留原待确认会话，下一句说「取消」仍能取消原任务
        sessions.unlock_site(cid, force=True, bypass_code=True)
        app.state.llm = _FakeLLM(
            [
                {"intent": "GOTO_GOAL", "slots": {"goal": "p1"}},
                {"intent": "GOTO_GOAL", "slots": {"goal": "p4"}},
            ],
            '{"intents":[{"intent":"GOTO_GOAL","slots":{"goal":"p1"}},{"intent":"GOTO_GOAL","slots":{"goal":"p4"}}]}',
        )
        client.post("/api/voice/text", headers=headers, json={"text": "去p1然后去p4"})
        app.state.llm = _FakeLLM(
            [],
            '{"intents":[],"reply":"我正等你确认任务呢，要去的话说确认就行。"}',
            chitchat_reply="我正等你确认任务呢，要去的话说确认就行。",
        )
        r_mid_chat = client.post(
            "/api/voice/text", headers=headers, json={"text": "你会唱歌吗", "channel": "cabin"}
        ).json()
        r_after_cancel = client.post("/api/voice/text", headers=headers, json={"text": "取消"}).json()

        # 连续闲聊状态机：第 1 次保持 listening，第 2 次退回 standby，中间有真指令清零计数，awaiting 永不退回 standby
        n1, s1 = routes_voice._next_wake_after_utterance(
            {"chitchat": True, "awaiting": False, "intents": []},
            cont_s=15,
            chitchat_streak=0,
            max_chitchat_streak=2,
        )
        n2, s2 = routes_voice._next_wake_after_utterance(
            {"chitchat": True, "awaiting": False, "intents": []},
            cont_s=15,
            chitchat_streak=s1,
            max_chitchat_streak=2,
        )
        n_cmd, s_cmd = routes_voice._next_wake_after_utterance(
            {"chitchat": False, "awaiting": False, "intents": [{"name": "QUERY_BATTERY"}]},
            cont_s=15,
            chitchat_streak=s1,
            max_chitchat_streak=2,
        )
        n_wait, s_wait = routes_voice._next_wake_after_utterance(
            {"chitchat": True, "awaiting": True, "intents": []},
            cont_s=15,
            chitchat_streak=1,
            max_chitchat_streak=2,
        )
        qa_all = client.get("/api/voice/audit", headers=headers).json()
        chat_rec = next((it for it in qa_all.get("items", []) if it.get("rawInput") == "你是傻冒吗？" and it["nlu"].get("via") == "llm_chitchat"), None)
        check(
            "9.闲聊只读回复+否定动作屏蔽+待确认保护+连续2次闲聊退回待命",
            ("🤖" not in cleaned and "*" not in cleaned and "我可不傻" in cleaned)
            and p_chat == []
            and bool(r_chat)
            and len(p_mix or []) == 1
            and r_mix == ""
            and r_chat_cabin.get("succeed") is True
            and r_chat_cabin.get("chitchat") is True
            and r_chat_cabin.get("target") == "vehicle"
            and "不傻" in (r_chat_cabin.get("utterance") or "")
            and r_chat_neg_q.get("chitchat") is True
            and r_chat_polar_goto.get("chitchat") is True
            and r_chat_polar_chg.get("chitchat") is True
            and r_chat_neg_query.get("chitchat") is True
            and r_chat_neg_cmd.get("utterance") == ""
            and not r_chat_neg_cmd.get("chitchat")
            and r_chat_neg_goto.get("utterance") == ""
            and not r_chat_neg_goto.get("chitchat")
            and r_chat_off.get("utterance") == ""
            and r_mid_chat.get("chitchat") is True
            and r_mid_chat.get("awaiting") is True
            and "已取消" in (r_after_cancel.get("utterance") or "")
            and (n1, s1) == ("listening", 1)
            and (n2, s2) == ("standby", 2)
            and (n_cmd, s_cmd) == ("listening", 0)
            and (n_wait, s_wait) == ("listening", 2)
            and chat_rec is not None
            and chat_rec["nlu"].get("chitchatReply") == "我可不傻，专心干活的智能叉车了解一下，要去哪取货？",
            f"cabin={r_chat_cabin.get('utterance')!r} neg_cmd={r_chat_neg_cmd.get('utterance')!r} mid={r_mid_chat.get('awaiting')} cancel={r_after_cancel.get('utterance')!r} wake={(n1,s1),(n2,s2),(n_cmd,s_cmd),(n_wait,s_wait)}",
        )

        # 10. 具身实时感知 + 2~3 轮短记忆滑动/TTL/隔离/STOP清空 + 尾轮告别提示渲染
        import datetime as _dt
        from app.hmi.history import FlowHistory
        from app.nlu.chitchat_ctx import ShortTermMemory, build_embodied_context
        from app.nlu.prompts import system_prompt

        fh = FlowHistory(root / "history")
        fh.append({"flowId": "f1", "flowName": "拿料", "status": "succeeded", "startedTs": now_ms(), "endedTs": now_ms()})
        fh.append({"flowId": "f2", "flowName": "回充", "status": "failed", "startedTs": now_ms(), "endedTs": now_ms()})
        jarvis._state_cache = {
            "battery": 22,
            "charing": False,
            "mode": "Idle",
            "alarm": "normal",
            "fork_info": {"auto_mode": True, "loaded": False},
        }
        app.state.flow_history = fh
        emb = build_embodied_context(
            jarvis, fh, now_dt=_dt.datetime(2026, 12, 31, 11, 25, tzinfo=_dt.timezone(_dt.timedelta(hours=8)))
        )
        mem = ShortTermMemory(max_turns=3, ttl_s=60.0)
        mem.record("c1", "u1", "a1", now_mono=100.0)
        mem.record("c1", "u2", "a2", now_mono=110.0)
        mem.record("c1", "u3", "a3", now_mono=120.0)
        mem.record("c1", "u4", "a4", now_mono=130.0)
        m_keep = mem.get("c1", now_mono=150.0)
        m_expired = mem.get("c1", now_mono=200.0)

        sp = system_prompt(
            5,
            chitchat_context={
                "embodied": emb,
                "history": [{"user": "讲个冷笑话", "assistant": "叉车最怕冷笑话"}],
                "closing": True,
            },
        )
        # 端到端链路：第 1 轮闲聊写入记忆 → 第 2 轮把记忆与具身状态传给 LLM → 喊「停止」清空记忆
        routes_voice._chitchat_memory(type("R", (), {"app": app})()).clear(cid)
        cap_llm = _FakeLLM([], '{"intents":[],"reply":"叉车最怕冷笑话"}', chitchat_reply="叉车最怕冷笑话")
        app.state.llm = cap_llm
        client.post("/api/voice/text", headers=headers, json={"text": "讲个冷笑话", "channel": "cabin"})
        client.post("/api/voice/text", headers=headers, json={"text": "再来一个", "channel": "cabin"})
        ctx_turn2 = cap_llm.last_chitchat_context or {}
        client.post("/api/voice/text", headers=headers, json={"text": "停止", "channel": "cabin"})
        mem_after_stop = app.state.chitchat_memory.get(cid)
        check(
            "10.具身实时感知+3轮滑动短记忆(TTL/截断/STOP清空)+尾轮提示注入",
            "2026-12-31 星期四 上午11:25" in emb.get("timeStr", "")
            and emb.get("battery") == 22
            and emb.get("loaded") is False
            and emb.get("todayTotal") == 2
            and emb.get("todaySucceeded") == 1
            and [t["user"] for t in m_keep] == ["u2", "u3", "u4"]
            and m_expired == []
            and "【具身实时状态】" in sp
            and "【最近对话】" in sp
            and "【尾轮提示】" in sp
            and len(ctx_turn2.get("history") or []) == 1
            and (ctx_turn2.get("history") or [{}])[0].get("user") == "讲个冷笑话"
            and (ctx_turn2.get("embodied") or {}).get("battery") == 22
            and mem_after_stop == [],
            f"emb={emb} turn2_hist={ctx_turn2.get('history')} after_stop={mem_after_stop}",
        )

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n[voice-audit] 总结：{passed}/{len(RESULTS)} 通过", flush=True)
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
