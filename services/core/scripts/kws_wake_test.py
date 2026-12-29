"""离线语音唤醒（KWS）与自适应 VAD 单元/集成测试。

前置条件：无需外部服务，直接加载本地 KWS 模型和 FastAPI TestClient 验证：
1. 中文唤醒词转拼音 token 校验（含非法输入拦截）
2. 自定义唤醒词热切换（`PUT /api/hmi/settings` 更新 `wakeWord` -> `KwsManager` 热重载 -> `GET /api/voice/wake-status` 验证）
3. 真实音频唤醒命中验证（用模型自带 test_wavs/4.wav + 动态唤醒词「蒋友伯」）
4. `/ws/wake` 完整协议流：待命唤醒 -> 回复「好的，我在」 -> `tts_done` -> 自动进入聆听 -> 超时回待命
5. AdaptiveSpeechVad：静音超时、语音起止检测与 pre-roll 保留
"""
import math
import struct
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from app.api.routes_voice import is_vehicle_motion_or_task_active, is_wake_sleep_phrase
from app.asr.kws import AdaptiveSpeechVad, StandbySilenceGate, zh_phrase_to_kws_tokens
from app.main import app
from app.nlu.rules import correct_asr
from app.tasks.dialogue import ParamDialogue


def _make_sine(freq: float, amp: int, dur_s: float, sr: int = 16000) -> bytes:
    n = int(sr * dur_s)
    vals = [int(amp * math.sin(2.0 * math.pi * freq * i / sr)) for i in range(n)]
    return struct.pack(f"<{n}h", *vals)


def _make_silence(dur_s: float, sr: int = 16000) -> bytes:
    return b"\x00\x00" * int(sr * dur_s)


def test_pinyin_tokens():
    toks = zh_phrase_to_kws_tokens("你好，玖物")
    assert toks == ["n", "ǐ", "h", "ǎo", "j", "iǔ", "w", "ù"], f"unexpected tokens: {toks}"
    try:
        zh_phrase_to_kws_tokens("a")
        raise AssertionError("single ascii should fail")
    except ValueError:
        pass
    try:
        zh_phrase_to_kws_tokens("好")
        raise AssertionError("single hanzi should fail")
    except ValueError:
        pass
    assert zh_phrase_to_kws_tokens("停", min_len=1) == ["t", "íng"], "single char active stop should work"
    assert correct_asr("到P6点取货，并运回P1放火。") == "到P6点取货，并运回P1放货。"
    assert correct_asr("自动举过。") == "自动取货。"
    assert correct_asr("执行任务流，占板识别取货。") == "执行任务流，栈板识别取货。"
    for phrase in ("退出", "退出。", "退出吧", "退出对话", "回到待命", "退下", "不用了", "再见"):
        assert is_wake_sleep_phrase(phrase), f"should match sleep phrase: {phrase}"
    assert not is_wake_sleep_phrase("前进")
    assert not is_wake_sleep_phrase("退后两米")
    print("[PASS] 1. 中文唤醒词拼音转换、合法性校验与退出待命词识别")


def test_vad():
    vad = AdaptiveSpeechVad(timeout_s=3.0, silence_end_s=0.6, min_speech_rms=300.0)
    # 1) 静音超过 3s -> timeout
    ev = "idle"
    for _ in range(35):
        ev, _ = vad.feed(_make_silence(0.1))
        if ev == "timeout":
            break
    assert ev == "timeout", f"expected timeout, got {ev}"

    # 2) 语音开始 + 停顿 -> speech_start -> speech_end
    vad.reset(timeout_s=10.0)
    saw_start = False
    pcm_out = b""
    for chunk in [_make_silence(0.1)] * 3 + [_make_sine(440, 4000, 0.1)] * 6 + [_make_silence(0.1)] * 8:
        ev, data = vad.feed(chunk)
        if ev == "speech_start":
            saw_start = True
        elif ev == "speech_end":
            pcm_out = data
            break
    assert saw_start, "VAD did not trigger speech_start"
    assert len(pcm_out) >= 16000 * 2 * 0.5, f"VAD pcm too short: {len(pcm_out)}"

    # 3) 单字短促语音（100ms 爆发）也能触发 speech_start，不被 180ms 门槛吞掉
    vad.reset(timeout_s=10.0)
    saw_short_start = False
    short_end = b""
    for chunk in [_make_silence(0.1)] * 2 + [_make_sine(440, 4000, 0.1)] * 1 + [_make_silence(0.1)] * 8:
        ev, data = vad.feed(chunk)
        if ev == "speech_start":
            saw_short_start = True
        elif ev == "speech_end":
            short_end = data
            break
    assert saw_short_start and len(short_end) > 0, "short 100ms single-char utterance was dropped by VAD"

    # 4) 高底噪突增（说话后电机底噪从 0 升至 550 RMS）仍应在合理时间内收尾，不拖满 max_utterance_s=12s
    vad_noisy = AdaptiveSpeechVad(timeout_s=10.0, silence_end_s=0.8, max_utterance_s=12.0, min_speech_rms=350.0)
    motor_noise = _make_sine(120, 780, 0.1)  # RMS ~ 550
    loud_voice = _make_sine(440, 6000, 0.1)  # RMS ~ 4242
    ended_at = None
    chunks = [_make_silence(0.1)] * 3 + [loud_voice] * 5 + [motor_noise] * 50
    for idx, chunk in enumerate(chunks):
        ev, _ = vad_noisy.feed(chunk)
        if ev == "speech_end":
            ended_at = idx
            break
    assert ended_at is not None and ended_at < 35, f"noisy VAD stalled until max_utterance_s: ended_at={ended_at}"
    print(f"[PASS] 2. 自适应 VAD 静音超时、100ms 短词捕获与高噪收尾 (captured {len(pcm_out)} bytes, noisy_end={ended_at})")


def test_silence_gate():
    gate = StandbySilenceGate(sample_rate=16000, min_rms=120.0, hangover_s=0.5, preroll_s=0.3)
    silent = _make_silence(0.1)
    loud = _make_sine(440, 2000, 0.1)

    went_idle_count = 0
    fed_during_silence = 0
    for _ in range(10):
        out, went_idle = gate.filter(silent)
        if went_idle:
            went_idle_count += 1
        if out:
            fed_during_silence += 1
    assert went_idle_count == 1, f"expected 1 idle transition, got {went_idle_count}"
    assert fed_during_silence == 4, f"expected 4 hangover chunks before idle, got {fed_during_silence}"

    # 休眠后持续静音完全跳过
    for _ in range(5):
        out, went_idle = gate.filter(silent)
        assert out == b"" and not went_idle

    # 突然来声：应带上 pre-roll 一起吐出，避免吞首字
    woke, went_idle = gate.filter(loud)
    assert not went_idle
    assert len(woke) >= len(loud) * 3, f"expected pre-roll + loud chunk, got {len(woke)} bytes"
    print(f"[PASS] 2b. 待命静音门控休眠跳过与 pre-roll 瞬时恢复 (woke {len(woke)} bytes)")


def test_api_and_ws_wake():
    kws = app.state.kws
    assert kws.available, f"KWS model not available: {kws.status()}"
    hmi = app.state.hmi_store
    orig = hmi.get_public()
    client = TestClient(app)

    try:
        # 配对本机 kiosk
        kiosk_tok = app.state.console_store.kiosk_token()
        r = client.post("/api/pair/local", json={"kioskToken": kiosk_tok})
        assert r.status_code == 200, r.text
        pair_token = r.json()["pairToken"]
        headers = {"Authorization": f"Bearer {pair_token}"}

        # 校验无效唤醒词被 400 拒绝
        r_bad = client.put("/api/hmi/settings", json={"wakeWord": "123"}, headers=headers)
        assert r_bad.status_code == 400 and r_bad.json().get("error") == "invalid_wake_word", r_bad.text

        # 热切换到模型自带 test_wavs/4.wav 的词「蒋友伯」进行真实音频端到端唤醒测试
        r_ok = client.put(
            "/api/hmi/settings",
            json={"wakeEnabled": True, "wakeWord": "蒋友伯", "wakeSensitivity": "medium", "wakeContinuousSeconds": 15},
            headers=headers,
        )
        assert r_ok.status_code == 200 and r_ok.json()["wakeWord"] == "蒋友伯", r_ok.text

        st = client.get("/api/voice/wake-status", headers=headers).json()
        assert st["available"] and st["wakeWord"] == "蒋友伯", st
        assert "停" in (st.get("activeStopWords") or []), st
        assert "知道了" not in (st.get("quickCommands") or []), st
        assert kws.is_stop_keyword("停") is True
        assert kws.create_stop_stream()[2] is not None
        assert kws.create_active_stop_stream()[2] is not None

        wav_path = Path(st["modelDir"]) / "test_wavs" / "4.wav"
        with wave.open(str(wav_path), "rb") as w:
            raw_pcm = w.readframes(w.getnframes())

        with client.websocket_connect("/ws/wake") as ws:
            ws.send_json({"pairToken": pair_token})
            m1 = ws.receive_json()
            m2 = ws.receive_json()
            assert m1["type"] == "wake_ready" and m1["status"]["available"]
            assert m2["type"] == "wake_state" and m2["state"] == "standby"

            # 先喂 2.5s 纯静音触发静音门控休眠，再喂真实人声 wav + 尾静音，验证门控不会漏唤
            full = _make_silence(2.5) + raw_pcm + _make_silence(0.6)
            chunk_size = 3200
            detected = None
            for i in range(0, len(full), chunk_size):
                ws.send_bytes(full[i : i + chunk_size])
                # 喂入过程中检查服务端是否命中
            # 读回唤醒事件
            detected = ws.receive_json()
            assert detected["type"] == "wake_detected", f"expected wake_detected, got {detected}"
            assert detected["keyword"] == "蒋友伯", detected
            assert detected["utterance"] == "好的，我在", detected

            # 前端播完「好的，我在」后回传 tts_done -> 自动进入 15 秒 listening
            ws.send_json({"event": "tts_done"})
            m_listen = ws.receive_json()
            assert m_listen["type"] == "wake_state" and m_listen["state"] == "listening", m_listen
            assert m_listen["timeoutMs"] == 15000, m_listen

            # 客户端主动 sleep -> 回到 standby
            ws.send_json({"event": "sleep"})
            m_standby = ws.receive_json()
            assert m_standby["type"] == "wake_state" and m_standby["state"] == "standby", m_standby

        print("[PASS] 3. 自定义唤醒词热更新 + /ws/wake 真实音频端到端唤醒与连续对话状态流转")
    finally:
        # 还原本地 hmi.json 与 KWS 配置到初始值
        hmi.update({
            "wakeEnabled": orig["wakeEnabled"],
            "wakeWord": orig["wakeWord"],
            "wakeSensitivity": orig["wakeSensitivity"],
            "wakeContinuousSeconds": orig["wakeContinuousSeconds"],
        })
        kws.reload(orig["wakeWord"], orig["wakeSensitivity"])


def test_dynamic_motion_stop_and_preemption():
    """验证：
    1. 静止/运动状态精准判定（is_vehicle_motion_or_task_active）；
    2. 静止待命态不会喂单字「停」，运动态（watchdog.is_moving / mode!=Idle）激活单字「停」并可在 TTS 播报期直接抢占急停；
    3. 确认长话术动态延长超时 + 无挂起操作时说「取消」返回友好话术。
    """
    import time as _time

    # 1) 运动/任务态判定单元测试
    class _FakeApp:
        class state:
            watchdog = type("W", (), {"is_moving": staticmethod(lambda: False)})()
            flow_engine = type("F", (), {"status": staticmethod(lambda: {"flowStatus": "idle"})})()
            tracer = type("T", (), {"current_mission": staticmethod(lambda: None)})()
            jarvis = type("J", (), {"_state_cache": {"mode": "Idle", "vel": "0,0"}})()

    assert is_vehicle_motion_or_task_active(_FakeApp) is False
    _FakeApp.state.watchdog = type("W", (), {"is_moving": staticmethod(lambda: True)})()
    assert is_vehicle_motion_or_task_active(_FakeApp) is True
    _FakeApp.state.watchdog = type("W", (), {"is_moving": staticmethod(lambda: False)})()
    _FakeApp.state.jarvis._state_cache = {"mode": "ModeAutoDrive", "vel": "0,0"}
    assert is_vehicle_motion_or_task_active(_FakeApp) is True
    _FakeApp.state.jarvis._state_cache = {"mode": "Idle", "vel": "0.35,0"}
    assert is_vehicle_motion_or_task_active(_FakeApp) is True
    _FakeApp.state.jarvis._state_cache = {"mode": "Idle", "vel": "0,0"}
    _FakeApp.state.flow_engine = type("F", (), {"status": staticmethod(lambda: {"flowStatus": "running"})})()
    assert is_vehicle_motion_or_task_active(_FakeApp) is True

    # 2) 长确认话术动态超时：120 字确认话术在 35s 后仍未过期（原固定 30s 会误报 timeout）
    dlg = ParamDialogue(idle_timeout_ms=30_000, ttl_ms=120_000)
    long_summary = "第1步在p6栈板识别取货（前置点p4，观察85毫米，入叉85毫米，抬升500毫米，缩回），第2步运回p1放货（前置点p7，对位500毫米，放货85毫米，缩回），第3步运回p6放货（前置点p4，对位500毫米，放货85毫米，缩回）"
    dlg.start_inline_flow_confirm("c1", {"id": "f1", "nodes": [], "edges": []}, long_summary, 3)
    dlg._sessions["c1"]["activity"] = int(_time.time() * 1000) - 35_000
    assert dlg.current("c1") is not None, "long confirm dialog should not expire at 35s"
    dlg._sessions["c1"]["activity"] = int(_time.time() * 1000) - 80_000
    assert dlg.check_timeout("c1") is True, "long confirm dialog should expire past dynamic timeout"

    # 3) TTS 播报期 + 运动态单字「停」抢占 & 无挂起取消友好话术
    kws = app.state.kws
    client = TestClient(app)
    kiosk_tok = app.state.console_store.kiosk_token()
    pair_token = client.post("/api/pair/local", json={"kioskToken": kiosk_tok}).json()["pairToken"]
    headers = {"Authorization": f"Bearer {pair_token}"}

    r_can = client.post("/api/voice/text", headers=headers, json={"text": "取消"})
    assert r_can.status_code == 200 and r_can.json().get("succeed") is True, r_can.text
    assert r_can.json().get("utterance") == "当前没有待取消的操作", r_can.json()

    orig_feed = kws.feed
    orig_moving = app.state.watchdog._moving
    fed_active_spotter = []

    def _mock_feed(spotter, stream, pcm16, sample_rate=16000):
        if spotter is kws._active_stop_spotter:
            fed_active_spotter.append(len(pcm16))
            return "停"
        return ""

    try:
        kws.feed = _mock_feed
        # 静止态发送音频：不应触发单字「停」spotter
        app.state.watchdog._moving = False
        app.state.jarvis._state_cache = {"mode": "Idle", "vel": "0,0"}
        with client.websocket_connect("/ws/wake") as ws:
            ws.send_json({"pairToken": pair_token})
            ws.receive_json()  # wake_ready
            ws.receive_json()  # standby
            ws.send_bytes(_make_sine(440, 3000, 0.1))
            ws.send_json({"event": "sleep"})
            ws.receive_json()  # standby(sleep)
        assert not fed_active_spotter, f"idle state must not feed single-char active stop spotter: {fed_active_spotter}"

        # 运动态 + TTS 播报中：应立即喂入单字「停」spotter 并抢占返回 offlineStop=True
        app.state.watchdog._moving = True
        with client.websocket_connect("/ws/wake") as ws:
            ws.send_json({"pairToken": pair_token})
            ws.receive_json()  # wake_ready
            ws.receive_json()  # standby
            ws.send_json({"event": "tts_state", "speaking": True})
            ws.send_bytes(_make_sine(440, 3000, 0.1))
            res = ws.receive_json()
            assert res.get("type") == "wake_result" and res.get("offlineStop") is True, res
            assert res.get("text") == "停" and res.get("utterance") == "已停止", res
        assert len(fed_active_spotter) >= 1
    finally:
        kws.feed = orig_feed
        app.state.watchdog._moving = orig_moving
        app.state.jarvis._state_cache = None

    print("[PASS] 4. 运动态动态单字「停」抢占（含 TTS 播报期）、静止零误触、长确认动态超时与孤立取消友好提示")


if __name__ == "__main__":
    test_pinyin_tokens()
    test_vad()
    test_silence_gate()
    test_api_and_ws_wake()
    test_dynamic_motion_stop_and_preemption()
    print("ALL KWS WAKE TESTS PASSED")
