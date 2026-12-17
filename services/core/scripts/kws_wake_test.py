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

from app.api.routes_voice import is_wake_sleep_phrase
from app.asr.kws import AdaptiveSpeechVad, StandbySilenceGate, zh_phrase_to_kws_tokens
from app.main import app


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
    print(f"[PASS] 2. 自适应 VAD 静音超时与起止端点检测 (captured {len(pcm_out)} bytes)")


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


if __name__ == "__main__":
    test_pinyin_tokens()
    test_vad()
    test_silence_gate()
    test_api_and_ws_wake()
    print("ALL KWS WAKE TESTS PASSED")
