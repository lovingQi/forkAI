#!/usr/bin/env python3
"""NLU 黄金语料集回归（方案E）：防规则/纠偏表改动引入回归。

纯规则层测试（parse_intent_rule + correct_asr），不依赖 LLM/服务，可离线秒级跑完。
每条语料：输入文本 → 期望意图名 + 关键 slot 断言。

用法（在 services/core 目录下）：
    .venv/bin/python scripts/nlu_corpus_test.py           # 全量跑
    .venv/bin/python scripts/nlu_corpus_test.py -v        # 打印每条明细
退出码：0=全过，1=有失败。
"""
import sys
from pathlib import Path

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))

from app.jarvis.station_names import (  # noqa: E402
    extract_dock_names,
    extract_path_point_names,
    find_dock_name,
    find_path_point_name,
    resolve_station_name,
)
from app.nlu.router import is_immediate_stop, rule_route, sanitize_slots  # noqa: E402
from app.nlu.rules import correct_asr, parse_intent_rule  # noqa: E402

# (输入, 期望意图, {slot: 期望值} 或 None)
CORPUS: list[tuple[str, str, dict | None]] = [
    # ---- 点动 ----
    ("前进", "MOVE_FWD", None),
    ("往前走", "MOVE_FWD", None),
    ("后退", "MOVE_BACK", None),
    ("倒车", "MOVE_BACK", None),
    ("左转", "TURN_LEFT", None),
    ("往左", "TURN_LEFT", None),
    ("右转", "TURN_RIGHT", None),
    ("停止", "STOP", None),
    ("停下", "STOP", None),
    ("急停", "STOP", None),
    # ---- 调速 ----
    ("快点", "SPEED_UP", None),
    ("加速", "SPEED_UP", None),
    ("慢点", "SPEED_DOWN", None),
    ("减速", "SPEED_DOWN", None),
    ("速度调到500", "SPEED_SET", {"n": 500}),
    ("速度调到1000", "SPEED_SET", {"n": 1000}),
    ("速度调到100%", "SPEED_SET", {"n": 100}),
    # ---- 货叉 ----
    ("升起货叉", "FORK_LIFT_UP", None),
    ("升叉", "FORK_LIFT_UP", None),
    ("放下货叉", "FORK_LIFT_DOWN", None),
    ("降叉", "FORK_LIFT_DOWN", None),
    ("升到150毫米", "FORK_LIFT_TO", {"n": 150}),
    ("升到15厘米", "FORK_LIFT_TO", {"n": 150}),
    ("升到1.5米", "FORK_LIFT_TO", {"n": 1500}),
    ("货叉调到210", "FORK_LIFT_TO", {"n": 210}),
    ("升一点", "FORK_LIFT_DELTA", {"delta": 50}),
    ("高一点", "FORK_LIFT_DELTA", {"delta": 50}),
    ("货叉再升50毫米", "FORK_LIFT_DELTA", {"delta": 50}),
    ("升高10厘米", "FORK_LIFT_DELTA", {"delta": 100}),
    ("降一点", "FORK_LIFT_DELTA", {"delta": -50}),
    ("低一点", "FORK_LIFT_DELTA", {"delta": -50}),
    ("货叉降低5厘米", "FORK_LIFT_DELTA", {"delta": -50}),
    ("再降30毫米", "FORK_LIFT_DELTA", {"delta": -30}),
    # ---- 货叉伸缩 ----
    ("伸出货叉", "FORK_EXTEND_OUT", None),
    ("货叉前移", "FORK_EXTEND_OUT", None),
    ("叉尺伸出", "FORK_EXTEND_OUT", None),
    ("收回货叉", "FORK_EXTEND_IN", None),
    ("货叉收回", "FORK_EXTEND_IN", None),
    ("叉尺收回", "FORK_EXTEND_IN", None),
    ("货叉伸出到300毫米", "FORK_EXTEND_TO", {"n": 300}),
    ("叉尺调到20厘米", "FORK_EXTEND_TO", {"n": 200}),
    ("货叉缩回到0毫米", "FORK_EXTEND_TO", {"n": 0}),
    ("伸一点", "FORK_EXTEND_DELTA", {"delta": 50}),
    ("往前伸一点", "FORK_EXTEND_DELTA", {"delta": 50}),
    ("叉尺再伸50毫米", "FORK_EXTEND_DELTA", {"delta": 50}),
    ("伸出10厘米", "FORK_EXTEND_DELTA", {"delta": 100}),
    ("缩一点", "FORK_EXTEND_DELTA", {"delta": -50}),
    ("往后缩一点", "FORK_EXTEND_DELTA", {"delta": -50}),
    ("叉尺收回5厘米", "FORK_EXTEND_DELTA", {"delta": -50}),
    ("再缩30毫米", "FORK_EXTEND_DELTA", {"delta": -30}),
    # ---- 旋转 ----
    ("原地转90度", "TASK_HEAD", {"angle": 90}),
    ("向左转45度", "TASK_HEAD", {"angle": 45}),
    ("向右转90度", "TASK_HEAD", {"angle": -90}),
    ("顺时针转90度", "TASK_HEAD", {"angle": -90}),
    ("逆时针转90度", "TASK_HEAD", {"angle": 90}),
    ("顺时针旋转30度", "TASK_HEAD", {"angle": -30}),
    ("逆时针旋转30度", "TASK_HEAD", {"angle": 30}),
    ("掉头", "TASK_HEAD", {"angle": 180}),
    # ---- 任务 ----
    ("从A点到B点", "TASK_FOLLOW_BACK", {"start_name": "A", "target_name": "B"}),
    ("从从A点到B点", "TASK_FOLLOW_BACK", {"start_name": "A", "target_name": "B"}),
    ("从P1点去P4点", "TASK_FOLLOW_BACK", {"start_name": "P1", "target_name": "P4"}),
    ("从p1到p4", "TASK_FOLLOW_BACK", {"start_name": "p1", "target_name": "p4"}),
    ("从1号区去2号区", "TASK_FOLLOW_BACK", {"start_name": "1号区", "target_name": "2号区"}),
    ("去P4点", "GOTO_GOAL", {"goal": "P4"}),
    ("运行到P1", "GOTO_GOAL", {"goal": "P1"}),
    ("运行至P4点", "GOTO_GOAL", {"goal": "P4"}),
    ("盲叉取货", "TASK_FOLLOW_BACK", {"get_pallet": True}),
    ("识别栈板", "TASK_GET_PALLET", None),
    ("自动取货", "TASK_GET_PALLET", None),
    ("栈板取货", "TASK_GET_PALLET", None),
    ("去充电", "TASK_CHARGE", None),
    ("回充", "TASK_CHARGE", None),
    ("去1号充电桩充电", "TASK_CHARGE", {"goal": "1号充电桩"}),
    ("复位任务", "TASK_RESET", None),
    ("任务复位", "TASK_RESET", None),
    ("复位", "TASK_RESET", None),
    ("货叉复位", "TASK_RESET", {"needforkreset": True}),
    ("任务复位并货叉复位", "TASK_RESET", {"needforkreset": True}),
    ("空闲", "IDLE", None),
    ("待机", "IDLE", None),
    # ---- 问答 ----
    ("电量多少", "QUERY_BATTERY", None),
    ("还有多少电", "QUERY_BATTERY", None),
    ("充电多长时间了？", "QUERY_CHARGE_DURATION", None),
    ("充电时间", "QUERY_CHARGE_DURATION", None),
    ("充了多久", "QUERY_CHARGE_DURATION", None),
    ("已经充电多久了", "QUERY_CHARGE_DURATION", None),
    ("你现在在充电吗", "QUERY_CHARGE_DURATION", None),
    ("现在在充电吗", "QUERY_CHARGE_DURATION", None),
    ("在不在充电", "QUERY_CHARGE_DURATION", None),
    ("有没有在充电", "QUERY_CHARGE_DURATION", None),
    ("正在充电吗", "QUERY_CHARGE_DURATION", None),
    ("充电状态", "QUERY_CHARGE_DURATION", None),
    ("查充电状态", "QUERY_CHARGE_DURATION", None),
    ("当前模式", "QUERY_MODE", None),
    ("什么模式", "QUERY_MODE", None),
    ("位置", "QUERY_POSE", None),
    ("在哪", "QUERY_POSE", None),
    ("叉高多少", "QUERY_FORK_HEIGHT", None),
    ("货叉多高", "QUERY_FORK_HEIGHT", None),
    ("叉尺多少", "QUERY_FORK_EXTEND", None),
    ("货叉伸出多少", "QUERY_FORK_EXTEND", None),
    ("有哪些点位", "QUERY_MAP_POINTS", None),
    ("地图有哪些点", "QUERY_MAP_POINTS", None),
    ("能去哪些点", "QUERY_MAP_POINTS", None),
    ("定位怎么样", "QUERY_LOCALIZATION", None),
    ("定位分多少", "QUERY_LOCALIZATION", None),
    ("定位模式", "QUERY_LOCALIZATION", None),
    ("电机状态", "QUERY_MOTOR", None),
    ("速度多少", "QUERY_SPEED", None),
    ("当前速度", "QUERY_SPEED", None),
    ("当前任务", "QUERY_TASK", None),
    ("在干什么", "QUERY_TASK", None),
    ("车况", "QUERY_STATUS", None),
    ("状态", "QUERY_STATUS", None),
    ("告警", "QUERY_ALARM", None),
    ("报警", "QUERY_ALARM", None),
    ("为什么停", "QUERY_ALARM_EXPLAIN", None),
    ("怎么回事", "QUERY_ALARM_EXPLAIN", None),
    # ---- 任务流控制 ----
    ("执行取货演示流程", "FLOW_START", {"name": "取货演示"}),
    ("开始回充流程", "FLOW_START", {"name": "回充"}),
    ("暂停任务", "FLOW_PAUSE", None),
    ("继续任务", "FLOW_RESUME", None),
    ("取消任务", "FLOW_CANCEL", None),
    # ---- 对话控制 ----
    ("确认", "CONFIRM", None),
    ("确认。确认。确认。", "CONFIRM", None),
    ("好的", "CONFIRM", None),
    ("是的", "CONFIRM", None),
    ("取消", "CANCEL", None),
    ("算了", "CANCEL", None),
    ("知道了", "ACK_FAILURE", None),
    ("我知道了", "ACK_FAILURE", None),
    ("确认报错", "ACK_FAILURE", None),
    ("清除报错", "ACK_FAILURE", None),
    # ---- 车前现场锁语音控制 ----
    ("解锁", "SITE_UNLOCK", None),
    ("解锁现场", "SITE_UNLOCK", None),
    ("现场解锁", "SITE_UNLOCK", None),
    ("获取控制权", "SITE_UNLOCK", None),
    ("取得控制权", "SITE_UNLOCK", None),
    ("接管控制权", "SITE_UNLOCK", None),
    ("锁定", "SITE_LOCK", None),
    ("锁定现场", "SITE_LOCK", None),
    ("结束现场", "SITE_LOCK", None),
    ("释放控制权", "SITE_LOCK", None),
    ("不要控制权", "SITE_LOCK", None),
    ("不需要控制权", "SITE_LOCK", None),
    # ---- 纠偏表覆盖（ASR 误识别 → 纠偏后命中）----
    ("掂量多少", "QUERY_BATTERY", None),       # 掂量→电量
    ("前经", "MOVE_FWD", None),                # 前经→前进
    ("作战", "TURN_LEFT", None),               # 作战→左转
    ("识别站板", "TASK_GET_PALLET", None),     # 站板→栈板
    ("暂板识别", "TASK_GET_PALLET", None),     # 暂板→栈板
    ("占板识别取货", "TASK_GET_PALLET", None), # 占板→栈板
    ("自动举过。", "TASK_GET_PALLET", None),   # 自动举过→自动取货
    ("到P7点。", "GOTO_GOAL", {"goal": "P7"}), # 「到X点」直走规则
    ("收回货差", "FORK_EXTEND_IN", None),      # 货差→货叉
    ("伸出差池", "FORK_EXTEND_OUT", None),     # 差池→叉尺
    # ---- P+数字同音纠偏、FLOW_START 首尾剥词与故障追问 ----
    ("执行任务P1到批6。", "FLOW_START", {"name": "P1到P6"}),
    ("执行流程演示流程", "FLOW_START", {"name": "演示"}),
    ("前往批四", "GOTO_GOAL", {"goal": "P4"}),
    ("去皮12点", "GOTO_GOAL", {"goal": "P12"}),
    ("去P六", "GOTO_GOAL", {"goal": "P6"}),
    ("去辟谣。", "GOTO_GOAL", {"goal": "P1"}),
    ("前往辟谣。", "GOTO_GOAL", {"goal": "P1"}),
    ("望辟谣。", "GOTO_GOAL", {"goal": "P1"}),
    ("去批料。", "GOTO_GOAL", {"goal": "P6"}),
    ("不要辟谣", "UNKNOWN", None),             # 非导航动词上下文不误纠
    ("怎么不走了", "QUERY_ALARM_EXPLAIN", None),
    ("啥原因", "QUERY_ALARM_EXPLAIN", None),
    # ---- 未识别（应为 UNKNOWN）----
    ("今天天气怎么样", "UNKNOWN", None),
    ("你好", "UNKNOWN", None),
    ("随便说点什么", "UNKNOWN", None),
]


def run() -> int:
    verbose = "-v" in sys.argv
    passed = failed = 0
    failures: list[str] = []
    for text, want_name, want_slots in CORPUS:
        got = parse_intent_rule(correct_asr(text))
        got_name = got["name"]
        ok = got_name == want_name
        slot_err = ""
        if ok and want_slots:
            for k, v in want_slots.items():
                gv = got["slots"].get(k)
                if gv != v:
                    ok = False
                    slot_err = f"slot {k}: 期望 {v!r} 实际 {gv!r}"
                    break
        if ok:
            passed += 1
            if verbose:
                print(f"  ✓ {text!r:24} → {got_name}")
        else:
            failed += 1
            msg = f"  ✗ {text!r:24} 期望 {want_name} 实际 {got_name} {slot_err}"
            failures.append(msg)
            print(msg)

    # 规则快路径门限（不调 LLM）
    gate: list[tuple[str, str, bool]] = [
        ("前进", "rule", False),
        ("停止", "rule", True),
        ("急停", "rule", True),
        ("升到150毫米", "rule", False),
        ("盲叉取货", "rule", False),
        ("后退不要前进", "need_llm", False),
        ("不要前进", "need_llm", False),
        ("不要停", "need_llm", False),
        ("升到2米然后去A区", "need_llm", False),
        ("原地旋转90度再从P1点去P4点", "need_llm", False),
        ("前往p1点取货，送到p2点", "need_llm", False),
        ("去p1取货然后去p2", "need_llm", False),
        ("去p1点，然后去p2点", "need_llm", False),
        ("前往p1点，再前往p2点", "need_llm", False),
        ("前往p1点再前往p2点", "need_llm", False),
        ("从p1到p2，再回到待机点", "need_llm", False),
        ("从p1到p2，然后去p3点", "need_llm", False),
        ("前往p1点取货，取完货之后送到p2点，再回到p0点", "need_llm", False),
        ("执行取货演示流程", "rule", False),
        ("运行演示流程", "rule", False),
        ("运行到P1", "rule", False),
        ("取得控制权", "rule", False),
        ("不要控制权", "rule", False),
        ("不要释放控制权", "need_llm", False),
        ("复位", "rule", False),
        ("状态", "rule", False),
        ("充电多长时间了？", "rule", False),
        ("充电时间", "rule", False),
        ("你现在在充电吗", "rule", False),
        ("有没有在充电", "rule", False),
        ("充电状态", "rule", False),
        ("在不在充电", "need_llm", False),
        ("你充电费贵不贵", "need_llm", False),
        ("执行任务", "need_llm", False),
        ("开始回充流程", "rule", False),
        ("前进，", "rule", False),
        ("顺时针转90度", "rule", False),
        ("逆时针转90度", "rule", False),
        ("确认。确认。确认。", "rule", False),
        ("到P7点。", "rule", False),
        ("到P6点取货，运到P7后再回到P6点放货。", "need_llm", False),
        ("到P6点取货，并运回P1放火。", "need_llm", False),
    ]
    for text, want_via, want_stop in gate:
        via, _ = rule_route(text)
        stop = is_immediate_stop(text)
        ok = via == want_via and stop == want_stop
        if ok:
            passed += 1
            if verbose:
                print(f"  ✓ gate {text!r:24} via={via} stop={stop}")
        else:
            failed += 1
            msg = (
                f"  ✗ gate {text!r:24} 期望 via={want_via} stop={want_stop} "
                f"实际 via={via} stop={stop}"
            )
            failures.append(msg)
            print(msg)

    # 站点名归一：剥「点」+ 按地图大小写匹配
    station_cases = [
        ("P1点", ["p1", "p4"], "p1"),
        ("P4点", ["p1", "p4"], "p4"),
        ("p1", ["p1", "p4"], "p1"),
        ("P1点", None, "p1"),
        ("1号区", None, "1号区"),
        ("A区", ["p1", "A区"], "A区"),
        ("A点", None, "a"),
    ]
    for spoken, names, want in station_cases:
        got = resolve_station_name(spoken, names)
        ok = got == want
        if ok:
            passed += 1
            if verbose:
                print(f"  ✓ station {spoken!r:8} → {got}")
        else:
            failed += 1
            msg = f"  ✗ station {spoken!r} 期望 {want!r} 实际 {got!r}"
            failures.append(msg)
            print(msg)

    payload = {
        "data": {
            "Objs": {
                "PathPoint": [{"name": "p1"}, {"name": "p4"}],
                "Dock": [{"name": "1号充电桩"}, {"name": "dockA"}],
            }
        }
    }
    extracted = extract_path_point_names(payload)
    ok = extracted == ["p1", "p4"]
    if ok:
        passed += 1
    else:
        failed += 1
        msg = f"  ✗ extract_path_point_names 期望 ['p1','p4'] 实际 {extracted!r}"
        failures.append(msg)
        print(msg)

    docks = extract_dock_names(payload)
    ok = (
        docks == ["1号充电桩", "dockA"]
        and find_dock_name("1号充电桩", docks) == "1号充电桩"
        and find_dock_name("docka", docks) == "dockA"
        and find_dock_name("99号充电桩", docks) is None
        and find_path_point_name("P1点", extracted) == "p1"
        and find_path_point_name("A区", extracted) is None
    )
    if ok:
        passed += 1
    else:
        failed += 1
        msg = f"  ✗ dock/pathpoint 严格校验失败 docks={docks!r}"
        failures.append(msg)
        print(msg)

    san = sanitize_slots(
        "TASK_FOLLOW_BACK",
        {"start_name": "P1点", "target_name": "P4点"},
        {},
    )
    ok = san.get("start_name") == "p1" and san.get("target_name") == "p4"
    if ok:
        passed += 1
    else:
        failed += 1
        msg = f"  ✗ sanitize follow_back 期望 p1/p4 实际 {san}"
        failures.append(msg)
        print(msg)

    total = passed + failed
    print(f"\n[nlu_corpus] 通过 {passed}/{total}（{passed / total * 100:.1f}%）")
    if failures:
        print(f"[nlu_corpus] 失败 {len(failures)} 条：")
        for f in failures:
            print(f)
    print("[nlu_corpus] 总体:", "PASS" if failed == 0 else "FAIL")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(run())
