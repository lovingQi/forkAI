#!/usr/bin/env python3
"""新手语音使用帮助（QUERY_HELP）全链路离线单元测试。

验证覆盖：
1. help_catalog.zh-CN.json 完整性（18 张卡覆盖语音/车载屏/建图/任务流/标定/调试屏）。
2. 本地关键词 + bigram 召回精准度（11 大功能模块实测）。
3. 规则安全门控：「怎么去p4取货」「去哪建图」「怎么前进」「怎么急停」「急停怎么解除」绝不误走动作/急停快路径；
   真正急停词「停止」「急停」「停下」「快停」仍 100% 立即直达 STOP。
4. 端到端 /api/voice/text：未解锁现场 + 手动模式下仍可用 QUERY_HELP，零车端控制调用；
   支持 LLM 双模态（ttsText 精简播报 + utterance 完整分步）与 LLM 不可用时无缝离线兜底（含手动模式实时提醒）。

用法（services/core 目录下）：
    .venv/bin/python scripts/help_center_test.py
"""
from __future__ import annotations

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
from app.help_center import load_help_catalog, search_help_cards  # noqa: E402
from app.nlu.router import is_immediate_stop, rule_route  # noqa: E402
from app.session.manager import SessionManager  # noqa: E402
from app.taskflow.engine import FlowEngine  # noqa: E402
from app.taskflow.store import FlowStore  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    print(f"[help-test] {'PASS' if cond else 'FAIL'}  {name}  {detail}", flush=True)


class _FakeJarvis:
    def __init__(self, *, manual: bool = False):
        self.manual = manual
        self.control_calls: list = []

    async def path_point_names(self):
        return ["p1", "p2", "p4", "待机点"]

    async def dock_names(self):
        return ["1号充电桩"]

    async def get_state(self):
        return {
            "battery": 88,
            "alarm": "normal",
            "mode": "Idle",
            "map_name": "warehouse.json",
            "fork_info": {"fork_height": 90, "fork_down": 75, "fork_up": 210, "auto_mode": not self.manual},
            "current_routes": {"routes": "TEMP_DEFAULT", "status": "idle"},
        }

    async def control(self, action, payload=None):
        self.control_calls.append((action, payload))
        return {"succeed": True}


class _FakeWatchdog:
    speed = 500
    rot_mag = 50

    def __init__(self):
        self.calls: list = []

    async def stop(self, *a, **k):
        self.calls.append(("stop", a, k))

    async def drive(self, *a, **k):
        self.calls.append(("drive", a, k))


class _FakeHelpLLM:
    def __init__(self, *, topic: str = "建图", fail_help: bool = False):
        self.enabled = True
        self._topic = topic
        self._fail_help = fail_help
        self.seen_live_ctx: dict | None = None
        self.seen_card_ids: list[str] = []

    async def extract_detailed(self, text: str, map_context=None):
        return (
            [{"intent": "QUERY_HELP", "slots": {"topic": self._topic}}],
            {"model": "fake-deepseek", "ms": 50, "error": None, "finish": "stop", "thinking": False},
        )

    async def answer_help(self, question: str, cards: list[dict], live_ctx: dict | None = None):
        self.seen_live_ctx = live_ctx
        self.seen_card_ids = [str(c.get("id")) for c in cards]
        if self._fail_help:
            return None, {"model": "fake-deepseek", "ms": 50, "error": "超时"}
        return (
            {
                "tts": "进入地图管理选2D或3D建图，遥控绕场扫完就能保存地图。",
                "detail": "【2D / 3D 在线建图】\n1. 打开「地图管理」\n2. 解锁现场后启动 2D/3D 建图\n3. 扫完保存并编辑点位",
            },
            {"model": "fake-deepseek", "ms": 80, "error": None},
        )


def main() -> int:
    # 1. 知识库完整性
    cards = load_help_catalog()
    ids = {c["id"] for c in cards}
    required_ids = {
        "quickstart", "voice_wake", "estop_safety", "site_lock", "auto_manual_mode",
        "motion_speed", "fork_control", "nav_pick_place", "compound_confirm", "taskflow",
        "query_faults", "charging", "hmi_overview", "mapping", "calibration",
        "console_pairing", "params_network", "history_audit",
    }
    valid_fields = all(
        c.get("title") and c.get("keywords") and c.get("summary_tts") and c.get("steps")
        for c in cards
    )
    check(
        "1.help_catalog全功能18张卡片结构完整",
        required_ids.issubset(ids) and valid_fields,
        f"count={len(cards)} missing={sorted(required_ids - ids)}",
    )

    # 2. 本地召回精准度
    retrieval_cases = [
        ("第一次用这台车怎么开始", "快速上手", "quickstart"),
        ("怎么紧急停车", "急停", "estop_safety"),
        ("急停后怎么恢复", "急停", "estop_safety"),
        ("怎么解锁现场拿控制权", "解锁", "site_lock"),
        ("怎么让你去p4取货", "取货", "nav_pick_place"),
        ("怎么新建并运行任务流", "任务流", "taskflow"),
        ("去哪建图和切3D地图", "建图", "mapping"),
        ("怎么给激光和底盘做自动标定", "标定", "calibration"),
        ("手机怎么扫码连接后台调试屏", "配对", "console_pairing"),
        ("车载屏首页和更多设置怎么用", "车载屏", "hmi_overview"),
        ("在哪改避障参数和WiFi网络", "参数", "params_network"),
        ("历史任务记录和推理日志在哪看", "任务记录", "history_audit"),
    ]
    bad_ret = []
    for q, topic, exp_id in retrieval_cases:
        got = search_help_cards(q, topic, top_k=3)
        if not got or got[0]["id"] != exp_id:
            bad_ret.append((q, got[0]["id"] if got else None, exp_id))
    check("2.全模块本地卡片召回Top1全命中(12/12)", not bad_ret, f"bad={bad_ret}")

    # 3. 规则安全门控：用法提问绝不误快路径，真实急停 100% 立即拦截
    must_need_llm = [
        "去哪建图",
        "去哪里标定",
        "怎么去p4取货",
        "怎么前进",
        "怎么解锁现场",
        "怎么急停",
        "急停怎么用",
        "怎么解除急停",
        "急停后怎么恢复",
        "急停之后怎么办",
        "第一次用这台车怎么开始",
    ]
    bad_gate = []
    for txt in must_need_llm:
        via, intents = rule_route(txt, {"nlu": {"rules_enabled": True}})
        if via != "need_llm":
            bad_gate.append((txt, via, intents))

    must_stop = ["停", "停止", "急停", "停下", "停车", "快停"]
    bad_stop = [t for t in must_stop if not is_immediate_stop(t)]
    check(
        "3.安全门控：用法问句不误触发动作/急停 + 真实急停100%毫秒直达",
        not bad_gate and not bad_stop,
        f"bad_gate={bad_gate} bad_stop={bad_stop}",
    )

    # 4. 端到端 /api/voice/text：未解锁现场 + 手动模式下支持 QUERY_HELP，LLM 双模态 + 离线兜底
    with tempfile.TemporaryDirectory(prefix="forkai-help-test-") as td:
        root = Path(td)
        cfg = load_config()
        cfg["tts"]["cloud"]["enabled"] = False
        sessions = SessionManager(cfg)
        bus = EventBus()
        jarvis = _FakeJarvis(manual=True)
        wd = _FakeWatchdog()
        flow_store = FlowStore(root / "flows")
        flow_engine = FlowEngine(cfg, flow_store, jarvis, bus)
        executor = IntentExecutor(cfg, sessions, jarvis, wd)
        executor.set_flow_engine(flow_engine)
        executor.set_flow_store(flow_store)

        llm_ok = _FakeHelpLLM(topic="建图", fail_help=False)
        app = FastAPI()
        app.include_router(routes_voice.router)
        app.state.cfg = cfg
        app.state.sessions = sessions
        app.state.bus = bus
        app.state.jarvis = jarvis
        app.state.executor = executor
        app.state.llm = llm_ok
        app.state.flow_store = flow_store
        app.state.flow_engine = flow_engine

        pair = sessions.pair_local()
        # 故意不解锁现场锁，且车辆在手动模式
        headers = {"Authorization": f"Bearer {pair['pairToken']}"}
        client = TestClient(app)

        r1 = client.post("/api/voice/text", headers=headers, json={"text": "去哪建图", "channel": "cabin"}).json()
        g1 = r1.get("helpGuide") or {}
        cat_resp = client.get("/api/voice/help/catalog", headers=headers).json()
        check(
            "4a.未解锁+手动模式下QUERY_HELP返回双模态+结构化helpGuide(仅含安全只读一键按钮)+目录API",
            r1.get("succeed") is True
            and (r1.get("intent") or {}).get("name") == "QUERY_HELP"
            and "地图管理" in (r1.get("utterance") or "")
            and "2D或3D建图" in (r1.get("ttsText") or "")
            and g1.get("id") == "mapping"
            and len(g1.get("steps") or []) >= 2
            and len(g1.get("safeExamples") or []) >= 2
            and all(ex not in ("解锁现场", "去p1取货送到p2", "停止", "前进") for ex in (g1.get("safeExamples") or []))
            and len(g1.get("relatedTopics") or []) >= 2
            and len(cat_resp.get("topics") or []) >= 18
            and llm_ok.seen_card_ids
            and llm_ok.seen_card_ids[0] == "mapping"
            and (llm_ok.seen_live_ctx or {}).get("manualMode") is True
            and (llm_ok.seen_live_ctx or {}).get("siteUnlocked") is False
            and not jarvis.control_calls
            and not wd.calls,
            f"guide={g1.get('id')} safe={g1.get('safeExamples')} topics={len(cat_resp.get('topics') or [])}",
        )

        # 4b. LLM 回答接口超时/失败时自动降级为离线手册模板并注入手动模式提醒，且安全口令严格剔除动作指令
        app.state.llm = _FakeHelpLLM(topic="快速上手", fail_help=True)
        r2 = client.post(
            "/api/voice/text", headers=headers, json={"text": "第一次用这台车怎么开始", "channel": "ptt"}
        ).json()
        g2 = r2.get("helpGuide") or {}
        check(
            "4b.LLM失败自动降级离线手册模板+注入手动模式实时提醒+动作口令仅放只读参考区",
            r2.get("succeed") is True
            and "新手快速上手总览" in (r2.get("utterance") or "")
            and "手动模式" in (r2.get("utterance") or "")
            and "手动模式" in (r2.get("ttsText") or "")
            and "手动模式" in (g2.get("liveTip") or "")
            and "去p1取货送到p2" not in (g2.get("safeExamples") or [])
            and "去p1取货送到p2" in (g2.get("voiceExamples") or [])
            and not jarvis.control_calls
            and not wd.calls,
            f"safe={g2.get('safeExamples')} ref={g2.get('voiceExamples')} tip={g2.get('liveTip')!r}",
        )

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n[help-test] 总结：{passed}/{len(RESULTS)} 通过", flush=True)
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
