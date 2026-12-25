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
from app.config import load_config  # noqa: E402
from app.events import EventBus  # noqa: E402
from app.executor import IntentExecutor  # noqa: E402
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
    def __init__(self, reply, raw_content: str):
        self._reply = reply
        self._raw = raw_content

    async def extract_detailed(self, text: str, map_context: dict | None = None):
        return self._reply, {
            "model": "fake-deepseek",
            "ms": 123,
            "error": None,
            "finish": "stop",
            "thinking": False,
            "contentPreview": self._raw[:200],
            "rawContent": self._raw,
            "reasoningPreview": "",
        }


class _FakeJarvis:
    def __init__(self):
        self._state_cache = {"map_name": "warehouse.json"}

    async def path_point_names(self):
        return ["p1", "p4"]

    async def dock_names(self):
        return ["1号充电桩"]

    async def get_state(self):
        return {
            "battery": 90,
            "alarm": "normal",
            "mode": "Idle",
            "map_name": "warehouse.json",
            "pose": "0,0,0",
            "fork_info": {"fork_height": 90, "fork_down": 75, "fork_up": 210, "fork_cur_dis": 0, "auto_mode": True},
            "current_routes": {"routes": "TEMP_DEFAULT", "status": "running"},
        }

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
        check("2.复合指令挂起确认后取消执行成功", r1.status_code == 200 and r2.status_code == 200, f"r1={r1.text} r2={r2.text}")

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

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n[voice-audit] 总结：{passed}/{len(RESULTS)} 通过", flush=True)
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
