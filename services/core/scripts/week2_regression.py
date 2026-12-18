#!/usr/bin/env python3
"""Week 2 出口检查（步骤34）：9 项一次跑通。

前置：mock-jarvis (:8080)、forkai-core (:19000) 已启动；云端 LLM key 用于复合/否定句。
脚本第 8 项仍会 pkill llama-server（历史侧车，运行时 NLU 已不依赖它）。

用法（services/core 目录下）：.venv/bin/python scripts/week2_regression.py
"""
import asyncio
import base64
import io
import json
import subprocess
import sys
import wave
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _site_helper import clear_site_via_kiosk

CORE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(CORE_ROOT))
WEB_DIR = CORE_ROOT.parent.parent / "apps" / "web"

BASE = "http://127.0.0.1:19000"
RESULTS: list = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, cond))
    print(f"[W2] {'PASS' if cond else 'FAIL'}  {name}  {detail}")


async def say(client: httpx.AsyncClient, token: str, text: str, channel: str = "ptt") -> dict:
    r = await client.post(
        f"{BASE}/api/voice/text",
        headers={"Authorization": f"Bearer {token}"},
        json={"text": text, "channel": channel},
        timeout=30,
    )
    return r.json()


async def state(client: httpx.AsyncClient, token: str) -> dict:
    r = await client.get(f"{BASE}/api/state", headers={"Authorization": f"Bearer {token}"})
    return r.json()


def wav_info(b64: str):
    raw = base64.b64decode(b64)
    with wave.open(io.BytesIO(raw), "rb") as w:
        frames = w.readframes(w.getnframes())
        return w.getframerate(), w.getnframes() / w.getframerate(), frames


async def main() -> int:
    # 预检：云端 LLM 承担复合/否定句；llama-server 侧车不再作为运行时 NLU
    print("[W2] 预检: 复合/否定句走云端 LLM，不依赖 llama-server")
    async with httpx.AsyncClient(timeout=30) as c:
        # ---- 1. 配对 + 现场解锁（已有持锁者时 force 接管，core 跨轮次内存持锁） ----
        code = (await c.post(f"{BASE}/api/pair/start")).json()["code"]
        conf = (await c.post(f"{BASE}/api/pair/confirm", json={"code": code})).json()
        token = conf["pairToken"]
        h = {"Authorization": f"Bearer {token}"}
        await clear_site_via_kiosk(c)
        site = (await c.get(f"{BASE}/api/site", headers=h)).json()
        un = await c.post(f"{BASE}/api/site/unlock", headers=h, json={"code": site["code"]})
        if un.status_code == 409:
            un = await c.post(
                f"{BASE}/api/site/unlock", headers=h,
                json={"code": site["code"], "force": True},
            )
        check("1.配对+现场解锁", un.status_code == 200 and un.json().get("succeed") is True)

        # ---- 2. 六任务语音触发 ----
        pose0 = (await state(c, token))["pose"]
        r = await say(c, token, "前进")
        ok1 = r["succeed"] and r["intent"]["name"] == "MOVE_FWD"
        r = await say(c, token, "原地转90度")
        ok2 = r["succeed"] and r["intent"]["name"] == "TASK_HEAD"
        await asyncio.sleep(1.5)
        pose1 = (await state(c, token))["pose"]
        ok2 = ok2 and pose1 != pose0
        r = await say(c, token, "升到150毫米")
        ok3 = r["succeed"] and r["intent"]["name"] == "FORK_LIFT_TO"
        r = await say(c, token, "从p1点到p4点")
        ok4 = r["succeed"] and r["utterance"].startswith("确认执行：")
        r = await say(c, token, "确认")
        ok4 = ok4 and r["succeed"] and r["utterance"].startswith("好的，从")
        r = await say(c, token, "识别栈板")
        ok5 = r["succeed"] and r["utterance"] == "请告诉我观察高度，多少毫米"
        r = await say(c, token, "100毫米")
        ok5 = ok5 and r["utterance"] == "请告诉我取货高度，多少毫米"
        r = await say(c, token, "100毫米")
        ok5 = ok5 and r["utterance"] == "挡板触发后需要抬起货叉吗"
        r = await say(c, token, "要")
        ok5 = ok5 and r["utterance"] == "请告诉我抬升到多少毫米"
        r = await say(c, token, "180毫米")
        ok5 = ok5 and r["utterance"] == "叉齿需要缩回吗"
        r = await say(c, token, "要")
        ok5 = ok5 and r["utterance"].startswith("确认执行：")
        r = await say(c, token, "确认")
        ok5 = ok5 and r["succeed"] and "栈板识别取货" in r["utterance"]
        r = await say(c, token, "去1号充电桩充电")
        ok6 = r["succeed"] and r["intent"]["name"] == "TASK_CHARGE"
        await asyncio.sleep(2.5)
        st = await state(c, token)
        ok3 = ok3 and st["fork_info"]["fork_height"] == 150
        ok6 = ok6 and st["charing"] is True
        check("2.六任务触发", all([ok1, ok2, ok3, ok4, ok5, ok6]),
              f"点动={ok1} head={ok2} fork150={ok3} fb确认={ok4} pallet={ok5} charge={ok6}")
        await say(c, token, "停止")  # 复位 charing

        # ---- 3. 参数追问 ----
        r1 = await say(c, token, "盲叉取货")
        r2 = await say(c, token, "p1点")
        r3 = await say(c, token, "p4点")
        r4 = await say(c, token, "确认")
        ok = (
            r1["utterance"] == "请告诉我起点"
            and r2["utterance"] == "请告诉我终点"
            and r3["utterance"].startswith("确认执行：")
            and r4["succeed"] and r4["utterance"].startswith("好的，从")
        )
        check("3.参数追问(盲叉取货)", ok,
              f"{r1['utterance']!r}→{r2['utterance']!r}→{r3['utterance']!r}→{r4['utterance']!r}")

        # ---- 4. 复合指令（使用地图中存在的 PathPoint p1）+ 不存在点位拦截 ----
        r = await say(c, token, "升到150毫米然后去p1点")
        names = [i["name"] for i in r.get("intents", [])]
        r_miss = await say(c, token, "去不存在的点")
        check("4.复合指令双意图+缺省点位拦截",
              r["succeed"] and names == ["FORK_LIFT_TO", "GOTO_GOAL"]
              and (not r_miss["succeed"]) and r_miss.get("errorCode") == "point_not_found"
              and r_miss.get("utterance") == "未找到点位",
              f"intents={names} last={r['utterance']!r} miss={r_miss.get('utterance')!r}/{r_miss.get('errorCode')!r}")
        await say(c, token, "停止")  # 结束 autodrive 动画，保证后续问答三连处于空闲态

        # ---- 5. 问答三连 ----
        r1 = await say(c, token, "速度多少")
        r2 = await say(c, token, "当前任务")
        r3 = await say(c, token, "为什么停")
        # 新 mock（真车语义）：/api/state 无 speed 字段 → vel 兜底 m/s 话术（停车后 vel=0）；
        # route 结束后 routes="TEMP_DEFAULT" → "当前没有任务"
        ok = (
            r1["utterance"] == "当前速度0.0米每秒"
            and r2["utterance"] == "当前没有任务"
            and r3["utterance"] == "当前没有告警，车辆正常"
        )
        check("5.问答三连", ok, f"{r1['utterance']!r} / {r2['utterance']!r} / {r3['utterance']!r}")

        # ---- 6. TTS 音频有效性（可解析 WAV、采样率 22050 或 24000、时长 0.3~10s） ----
        r = await say(c, token, "前进")
        rate, dur, frames = wav_info(r["audioBase64"])
        engine = r.get("ttsEngine")
        ok = rate in (22050, 24000) and 0.3 <= dur <= 10 and len(frames) > 0
        check("6.TTS 音频有效性", ok,
              f"ttsEngine={engine} rate={rate} 时长={dur:.2f}s bytes={len(frames)}")

        # ---- 7. 连续对话 30s 免唤醒（滚动续期：t=0/25/50 三次 cabin 指令） ----
        r = await say(c, token, "玖物玖物", channel="cabin")
        ok = r["succeed"] and r["intent"]["name"] == "WAKE"
        r = await say(c, token, "前进", channel="cabin")
        ok = ok and r["succeed"] and r["intent"]["name"] == "MOVE_FWD"
        await asyncio.sleep(25)
        r = await say(c, token, "后退", channel="cabin")
        ok25 = r["succeed"] and r["intent"]["name"] == "MOVE_BACK"
        await asyncio.sleep(25)
        r = await say(c, token, "前进", channel="cabin")
        ok50 = r["succeed"] and r["intent"]["name"] == "MOVE_FWD"
        # t=50s 已超初始 30s 窗口，仍成功 → 滚动续期生效
        check("7.连续对话滚动免唤醒", ok and ok25 and ok50,
              f"wake={ok} t25={ok25} t50={ok50}")
        await say(c, token, "停止")

        # ---- 8. 否定句不得执行被否动作（LLM 失败则整句不执行，禁止顶上规则首命中）----
        subprocess.run(["pkill", "-x", "llama-server"], check=False)
        await asyncio.sleep(1)
        r1 = await say(c, token, "前进")
        r2 = await say(c, token, "不要前进")
        names2 = [i["name"] for i in r2.get("intents", [])]
        r3 = await say(c, token, "后退不要前进")
        names3 = [i["name"] for i in r3.get("intents", [])]
        utt2 = r2.get("utterance") or ""
        utt3 = r3.get("utterance") or ""
        ok_fwd = r1["succeed"] and r1["intent"]["name"] == "MOVE_FWD"
        ok_neg = "MOVE_FWD" not in names2 and (
            (not names2 and r2.get("succeed") and utt2 == "")
            or r2.get("errorCode") == "nlu_fail"
            or "没听清" in utt2
        )
        ok_corr = "MOVE_FWD" not in names3 and (
            names3 == ["MOVE_BACK"]
            or r3.get("errorCode") == "nlu_fail"
            or "没听清" in utt3
        )
        check("8.否定句不回落被否动作", ok_fwd and ok_neg and ok_corr,
              f"前进={r1.get('intent', {}).get('name')} 不要前进={names2}/{utt2!r} "
              f"后退不要前进={names3}/{utt3!r}")
        await say(c, token, "停止")

        # ---- 9. 前端 typecheck + build ----
        tsc = subprocess.run(
            ["npx", "vue-tsc", "-b", "--force"], cwd=str(WEB_DIR),
            capture_output=True, timeout=300,
        )
        build = subprocess.run(
            ["npx", "vite", "build"], cwd=str(WEB_DIR),
            capture_output=True, timeout=300,
        )
        check("9.前端typecheck+build", tsc.returncode == 0 and build.returncode == 0,
              f"vue-tsc={tsc.returncode} vite={build.returncode}")

    fails = [n for n, ok in RESULTS if not ok]
    print(f"[W2] ===== 汇总: {len(RESULTS) - len(fails)}/{len(RESULTS)} PASS"
          + (f"，失败: {fails}" if fails else "，全部通过 ====="))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
