"""离线中文唤醒词引擎（sherpa-onnx KWS 3.3M）与自适应能量 VAD。

特性：
- 支持在车载屏配置里任意修改中文唤醒词（2~12 个汉字），通过 pypinyin 自动转为
  sherpa-onnx WenetSpeech 声母+带调韵母 token，热更新生效、无需重新训练或重启。
- 缺少模型文件或依赖时优雅降级（available=False），绝不影响 forkai-core 启动。
- 自适应噪声底噪 VAD：唤醒后自动录指令并检测句尾静音，支持连续对话超时回休眠。
"""
from __future__ import annotations

import collections
import math
import os
import re
import threading
from pathlib import Path
from typing import Any

import numpy as np

from ..config import CORE_ROOT

_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
_STRIP_PUNCT_RE = re.compile(r"[\s，,。\.！!？?、；;：:\-—_]+")

SENSITIVITY_PRESETS: dict[str, tuple[float, float]] = {
    "low": (1.2, 0.35),     # 厂房高噪防误唤醒
    "medium": (1.5, 0.25),  # 默认平衡
    "high": (1.8, 0.18),    # 远场更灵敏
}

DEFAULT_WAKE_WORD = "你好玖物"
DEFAULT_WAKE_SENSITIVITY = "medium"
DEFAULT_WAKE_CONTINUOUS_S = 15
DEFAULT_STOP_WORDS: tuple[str, ...] = ("停止", "停下", "停车", "急停", "停住", "别动", "快停")
DEFAULT_STOP_SCORE = 1.6
DEFAULT_STOP_THRESHOLD = 0.22
DEFAULT_ACTIVE_STOP_WORDS: tuple[str, ...] = ("停",)
DEFAULT_ACTIVE_STOP_SCORE = 1.5
DEFAULT_ACTIVE_STOP_THRESHOLD = 0.28
DEFAULT_QUICK_COMMANDS: tuple[str, ...] = (
    "电量多少",
    "叉高多少",
    "叉尺多少",
    "车况怎么样",
    "当前任务",
    "有哪些点位",
    "定位怎么样",
    "为什么停",
    "解锁现场",
    "获取控制权",
    "释放控制权",
    "结束现场",
    "清除报错",
    "确认报错",
    "暂停任务",
    "继续任务",
    "取消任务",
)
DEFAULT_QUICK_SCORE = 1.5
DEFAULT_QUICK_THRESHOLD = 0.30


def sanitize_wake_word(raw: str) -> str:
    """去除标点和空白，保留纯文本用于展示与校验。"""
    return _STRIP_PUNCT_RE.sub("", str(raw or "").strip())


def load_valid_tokens(tokens_path: Path) -> set[str]:
    out: set[str] = set()
    for line in tokens_path.read_text(encoding="utf-8").splitlines():
        parts = line.strip().split()
        if parts:
            out.add(parts[0])
    return out


def zh_phrase_to_kws_tokens(
    phrase: str,
    valid_tokens: set[str] | None = None,
    *,
    min_len: int = 2,
) -> list[str]:
    """将中文唤醒词转为 sherpa-onnx WenetSpeech 拼音声韵母 token 列表。"""
    cleaned = sanitize_wake_word(phrase)
    if not cleaned:
        raise ValueError("唤醒词不能为空")
    hans = _HAN_RE.findall(cleaned)
    if len(hans) != len(cleaned):
        raise ValueError("唤醒词目前仅支持中文汉字（可含逗号/空格）")
    if not (min_len <= len(hans) <= 12):
        raise ValueError(f"唤醒词长度需为 {min_len} 到 12 个汉字")

    from pypinyin import Style, lazy_pinyin

    tokens: list[str] = []
    for ch in hans:
        ini = lazy_pinyin(ch, style=Style.INITIALS, strict=False)[0]
        fin = lazy_pinyin(ch, style=Style.FINALS_TONE, strict=False)[0]
        if ini:
            if valid_tokens is not None and ini not in valid_tokens:
                raise ValueError(f"不支持的声母 {ini!r}（字：{ch}）")
            tokens.append(ini)
        if fin:
            cand = fin
            if valid_tokens is not None and cand not in valid_tokens:
                alt = cand.replace("v", "ü")
                if alt in valid_tokens:
                    cand = alt
                else:
                    raise ValueError(f"不支持的韵母 {fin!r}（字：{ch}）")
            tokens.append(cand)
    if not tokens:
        raise ValueError("唤醒词拼音解析为空")
    return tokens


def build_keywords_file_content(
    wake_word: str,
    valid_tokens: set[str] | None = None,
    extra_words: list[str] | None = None,
    stop_words: list[str] | tuple[str, ...] | None = None,
    stop_score: float | None = None,
    stop_threshold: float | None = None,
) -> str:
    """生成 sherpa-onnx keywords.txt 内容（支持为离线急停词配置独立分数/阈值）。"""
    lines: list[str] = []
    seen: set[str] = set()
    candidates = [wake_word] + list(extra_words or [])
    for raw in candidates:
        cleaned = sanitize_wake_word(raw)
        if not cleaned or cleaned in seen:
            continue
        try:
            toks = zh_phrase_to_kws_tokens(cleaned, valid_tokens)
        except Exception:
            if raw == wake_word:
                raise
            continue
        seen.add(cleaned)
        lines.append(f"{' '.join(toks)} @{cleaned}")

    suffix_parts: list[str] = []
    if stop_score is not None:
        suffix_parts.append(f":{float(stop_score):g}")
    if stop_threshold is not None:
        suffix_parts.append(f"#{float(stop_threshold):g}")
    stop_suffix = (" " + " ".join(suffix_parts)) if suffix_parts else ""
    for raw in list(stop_words or []):
        cleaned = sanitize_wake_word(raw)
        if not cleaned or cleaned in seen:
            continue
        try:
            toks = zh_phrase_to_kws_tokens(cleaned, valid_tokens)
        except Exception:
            continue
        seen.add(cleaned)
        lines.append(f"{' '.join(toks)}{stop_suffix} @{cleaned}")

    if not lines:
        raise ValueError("没有可用的唤醒词条目")
    return "\n".join(lines) + "\n"


def build_command_keywords_content(
    commands: list[str] | tuple[str, ...],
    valid_tokens: set[str] | None = None,
    score: float | None = None,
    threshold: float | None = None,
    *,
    min_len: int = 2,
) -> tuple[str, list[str]]:
    """生成独立 keywords.txt 内容，返回 (文件内容, 有效词列表)。"""
    lines: list[str] = []
    accepted: list[str] = []
    seen: set[str] = set()
    suffix_parts: list[str] = []
    if score is not None:
        suffix_parts.append(f":{float(score):g}")
    if threshold is not None:
        suffix_parts.append(f"#{float(threshold):g}")
    suffix = (" " + " ".join(suffix_parts)) if suffix_parts else ""
    for raw in list(commands or []):
        cleaned = sanitize_wake_word(raw)
        if not cleaned or cleaned in seen:
            continue
        try:
            toks = zh_phrase_to_kws_tokens(cleaned, valid_tokens, min_len=min_len)
        except Exception:
            continue
        seen.add(cleaned)
        accepted.append(cleaned)
        lines.append(f"{' '.join(toks)}{suffix} @{cleaned}")
    return ("\n".join(lines) + "\n" if lines else ""), accepted


def _find_model_files(model_dir: Path) -> dict[str, Path] | None:
    if not model_dir.is_dir():
        return None
    tokens = model_dir / "tokens.txt"
    if not tokens.is_file():
        return None

    def _pick(prefix: str) -> Path | None:
        # 优先 int8（~5MB 体积小、RK3588 CPU 占用极低），优先 epoch-12
        for pat in (
            f"{prefix}-epoch-12-*.int8.onnx",
            f"{prefix}-*.int8.onnx",
            f"{prefix}-epoch-12-*.onnx",
            f"{prefix}-*.onnx",
        ):
            hits = sorted(model_dir.glob(pat))
            if hits:
                return hits[0]
        return None

    enc = _pick("encoder")
    dec = _pick("decoder")
    joi = _pick("joiner")
    if not (enc and dec and joi):
        return None
    return {"tokens": tokens, "encoder": enc, "decoder": dec, "joiner": joi}


class KwsManager:
    """线程安全的离线唤醒词管理器，支持运行时热更新唤醒词与灵敏度。"""

    def __init__(self, cfg: dict, hmi_store: Any, data_root: Path):
        self._cfg = cfg
        self._hmi_store = hmi_store
        self._data_root = data_root
        self._lock = threading.RLock()
        self._spotter: Any = None
        self._stop_only_spotter: Any = None
        self._active_stop_spotter: Any = None
        self._cmd_spotter: Any = None
        self._version = 0
        self._available = False
        self._error = ""
        self._valid_tokens: set[str] | None = None
        self._files: dict[str, Path] | None = None
        self._wake_word = DEFAULT_WAKE_WORD
        self._sensitivity = DEFAULT_WAKE_SENSITIVITY

        kws_cfg = cfg.get("kws") or {}
        rel = str(kws_cfg.get("model_dir") or "models/kws/sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01")
        model_dir = Path(rel)
        if not model_dir.is_absolute():
            model_dir = CORE_ROOT / model_dir
        self._model_dir = model_dir
        self._num_threads = int(kws_cfg.get("num_threads", 1))
        self._keywords_file = data_root / "kws_keywords.txt"
        self._stop_only_keywords_file = data_root / "kws_stop_only.txt"
        self._active_stop_keywords_file = data_root / "kws_active_stop.txt"
        self._cmd_keywords_file = data_root / "kws_quick_commands.txt"
        raw_stops = kws_cfg.get("stop_words", DEFAULT_STOP_WORDS)
        self._stop_words: list[str] = [
            sanitize_wake_word(w) for w in (raw_stops or []) if sanitize_wake_word(w)
        ]
        self._stop_score = float(kws_cfg.get("stop_score", DEFAULT_STOP_SCORE))
        self._stop_threshold = float(kws_cfg.get("stop_threshold", DEFAULT_STOP_THRESHOLD))
        self._active_stop_words: set[str] = set()
        raw_active_stops = kws_cfg.get("active_stop_words", DEFAULT_ACTIVE_STOP_WORDS)
        self._motion_stop_words: list[str] = [
            sanitize_wake_word(w) for w in (raw_active_stops or []) if sanitize_wake_word(w)
        ]
        self._motion_stop_score = float(kws_cfg.get("active_stop_score", DEFAULT_ACTIVE_STOP_SCORE))
        self._motion_stop_threshold = float(kws_cfg.get("active_stop_threshold", DEFAULT_ACTIVE_STOP_THRESHOLD))
        self._active_motion_stop_words: list[str] = []
        raw_quick = kws_cfg.get("quick_commands", DEFAULT_QUICK_COMMANDS)
        self._quick_commands: list[str] = [
            sanitize_wake_word(w) for w in (raw_quick or []) if sanitize_wake_word(w)
        ]
        self._quick_score = float(kws_cfg.get("quick_score", DEFAULT_QUICK_SCORE))
        self._quick_threshold = float(kws_cfg.get("quick_threshold", DEFAULT_QUICK_THRESHOLD))
        self._active_quick_commands: list[str] = []

        self._init_files()
        pub = hmi_store.get_public()
        self.reload(
            wake_word=str(pub.get("wakeWord") or DEFAULT_WAKE_WORD),
            sensitivity=str(pub.get("wakeSensitivity") or DEFAULT_WAKE_SENSITIVITY),
        )

    def _init_files(self) -> None:
        self._files = _find_model_files(self._model_dir)
        if not self._files:
            self._available = False
            self._error = f"未找到 KWS 模型目录或文件：{self._model_dir}"
            print(f"[forkai-core] KWS 离线唤醒未就绪: {self._error}", flush=True)
            return
        try:
            self._valid_tokens = load_valid_tokens(self._files["tokens"])
        except Exception as e:
            self._available = False
            self._error = f"读取 tokens.txt 失败: {e}"
            print(f"[forkai-core] KWS 离线唤醒未就绪: {self._error}", flush=True)

    def validate_wake_word(self, word: str) -> str | None:
        """校验自定义唤醒词是否合法，合法返回 None，非法返回错误原因。"""
        try:
            zh_phrase_to_kws_tokens(word, self._valid_tokens)
            return None
        except Exception as e:
            return str(e)

    def _sync_cfg_wake_words(self, wake_word: str) -> None:
        cleaned = sanitize_wake_word(wake_word)
        if not cleaned:
            return
        existing = list(self._cfg.get("wakeWords") or [])
        merged = [cleaned]
        for w in existing:
            if w and w not in merged:
                merged.append(w)
        self._cfg["wakeWords"] = merged

    def reload(self, wake_word: str, sensitivity: str = DEFAULT_WAKE_SENSITIVITY) -> bool:
        """使用新唤醒词与灵敏度热重载 KeywordSpotter。"""
        with self._lock:
            cleaned = sanitize_wake_word(wake_word) or DEFAULT_WAKE_WORD
            sens = sensitivity if sensitivity in SENSITIVITY_PRESETS else DEFAULT_WAKE_SENSITIVITY
            self._wake_word = cleaned
            self._sensitivity = sens
            self._sync_cfg_wake_words(cleaned)

            if not self._files:
                self._init_files()
            if not self._files:
                return False

            try:
                import sherpa_onnx

                active_stops = [w for w in self._stop_words if w != cleaned]
                content = build_keywords_file_content(
                    cleaned,
                    self._valid_tokens,
                    stop_words=active_stops,
                    stop_score=self._stop_score,
                    stop_threshold=self._stop_threshold,
                )
                self._data_root.mkdir(parents=True, exist_ok=True)
                tmp = self._keywords_file.with_suffix(".txt.tmp")
                tmp.write_text(content, encoding="utf-8")
                os.replace(tmp, self._keywords_file)

                score, threshold = SENSITIVITY_PRESETS[sens]
                spotter = sherpa_onnx.KeywordSpotter(
                    tokens=str(self._files["tokens"]),
                    encoder=str(self._files["encoder"]),
                    decoder=str(self._files["decoder"]),
                    joiner=str(self._files["joiner"]),
                    num_threads=self._num_threads,
                    keywords_file=str(self._keywords_file),
                    keywords_score=score,
                    keywords_threshold=threshold,
                )
                self._spotter = spotter
                self._active_stop_words = set(active_stops)

                # 独立纯急停 Spotter（仅含双字急停词，不含唤醒词）：供 TTS 播报期与 ASR 识别期零误唤抢占急停
                stop_only_content, accepted_stop_only = build_command_keywords_content(
                    active_stops,
                    self._valid_tokens,
                    score=self._stop_score,
                    threshold=self._stop_threshold,
                    min_len=2,
                )
                if stop_only_content and accepted_stop_only:
                    tmp_stop = self._stop_only_keywords_file.with_suffix(".txt.tmp")
                    tmp_stop.write_text(stop_only_content, encoding="utf-8")
                    os.replace(tmp_stop, self._stop_only_keywords_file)
                    self._stop_only_spotter = sherpa_onnx.KeywordSpotter(
                        tokens=str(self._files["tokens"]),
                        encoder=str(self._files["encoder"]),
                        decoder=str(self._files["decoder"]),
                        joiner=str(self._files["joiner"]),
                        num_threads=self._num_threads,
                        keywords_file=str(self._stop_only_keywords_file),
                        keywords_score=self._stop_score,
                        keywords_threshold=self._stop_threshold,
                    )
                else:
                    self._stop_only_spotter = None

                # 运动/任务运行态专属单字急停 Spotter（默认仅「停」）：静止态完全关闭，运动中动态启用
                motion_candidates = [
                    w for w in self._motion_stop_words if w and w != cleaned and w not in self._active_stop_words
                ]
                motion_content, accepted_motion = build_command_keywords_content(
                    motion_candidates,
                    self._valid_tokens,
                    score=self._motion_stop_score,
                    threshold=self._motion_stop_threshold,
                    min_len=1,
                )
                if motion_content and accepted_motion:
                    tmp_act = self._active_stop_keywords_file.with_suffix(".txt.tmp")
                    tmp_act.write_text(motion_content, encoding="utf-8")
                    os.replace(tmp_act, self._active_stop_keywords_file)
                    self._active_stop_spotter = sherpa_onnx.KeywordSpotter(
                        tokens=str(self._files["tokens"]),
                        encoder=str(self._files["encoder"]),
                        decoder=str(self._files["decoder"]),
                        joiner=str(self._files["joiner"]),
                        num_threads=self._num_threads,
                        keywords_file=str(self._active_stop_keywords_file),
                        keywords_score=self._motion_stop_score,
                        keywords_threshold=self._motion_stop_threshold,
                    )
                    self._active_motion_stop_words = accepted_motion
                else:
                    self._active_stop_spotter = None
                    self._active_motion_stop_words = []

                # 独立快捷指令 Spotter：仅在已唤醒聆听态运行，隔离待命态零额外 CPU/误触
                exclude = {cleaned, *active_stops, *self._active_motion_stop_words}
                quick_candidates = [w for w in self._quick_commands if w not in exclude]
                cmd_content, accepted_quick = build_command_keywords_content(
                    quick_candidates,
                    self._valid_tokens,
                    score=self._quick_score,
                    threshold=self._quick_threshold,
                )
                if cmd_content and accepted_quick:
                    tmp_cmd = self._cmd_keywords_file.with_suffix(".txt.tmp")
                    tmp_cmd.write_text(cmd_content, encoding="utf-8")
                    os.replace(tmp_cmd, self._cmd_keywords_file)
                    self._cmd_spotter = sherpa_onnx.KeywordSpotter(
                        tokens=str(self._files["tokens"]),
                        encoder=str(self._files["encoder"]),
                        decoder=str(self._files["decoder"]),
                        joiner=str(self._files["joiner"]),
                        num_threads=self._num_threads,
                        keywords_file=str(self._cmd_keywords_file),
                        keywords_score=self._quick_score,
                        keywords_threshold=self._quick_threshold,
                    )
                    self._active_quick_commands = accepted_quick
                else:
                    self._cmd_spotter = None
                    self._active_quick_commands = []

                self._version += 1
                self._available = True
                self._error = ""
                print(
                    f"[forkai-core] KWS 已就绪 wakeWord='{cleaned}' sensitivity={sens} "
                    f"(score={score}, threshold={threshold}) stopWords={active_stops} "
                    f"activeStopWords={self._active_motion_stop_words} "
                    f"quickCommands={len(self._active_quick_commands)}",
                    flush=True,
                )
                return True
            except Exception as e:
                self._available = False
                self._error = str(e)
                print(f"[forkai-core] KWS 加载失败: {e}", flush=True)
                return False

    @property
    def available(self) -> bool:
        return self._available

    @property
    def version(self) -> int:
        return self._version

    def is_stop_keyword(self, hit: str) -> bool:
        cleaned = sanitize_wake_word(hit)
        return bool(
            cleaned
            and (cleaned in self._active_stop_words or cleaned in self._active_motion_stop_words)
        )

    def status(self) -> dict:
        pub = self._hmi_store.get_public()
        return {
            "available": self._available,
            "error": self._error,
            "enabled": bool(pub.get("wakeEnabled", True)),
            "wakeWord": str(pub.get("wakeWord") or self._wake_word),
            "stopWords": [w for w in self._stop_words if w in self._active_stop_words],
            "activeStopWords": list(self._active_motion_stop_words),
            "quickCommands": list(self._active_quick_commands),
            "sensitivity": str(pub.get("wakeSensitivity") or self._sensitivity),
            "continuousSeconds": int(pub.get("wakeContinuousSeconds", DEFAULT_WAKE_CONTINUOUS_S)),
            "modelDir": str(self._model_dir),
        }

    def create_stream(self) -> tuple[int, Any, Any]:
        with self._lock:
            if not self._available or self._spotter is None:
                return 0, None, None
            return self._version, self._spotter, self._spotter.create_stream()

    def create_stop_stream(self) -> tuple[int, Any, Any]:
        with self._lock:
            if not self._available or self._stop_only_spotter is None:
                return 0, None, None
            return self._version, self._stop_only_spotter, self._stop_only_spotter.create_stream()

    def create_active_stop_stream(self) -> tuple[int, Any, Any]:
        with self._lock:
            if not self._available or self._active_stop_spotter is None:
                return 0, None, None
            return self._version, self._active_stop_spotter, self._active_stop_spotter.create_stream()

    def create_command_stream(self) -> tuple[int, Any, Any]:
        with self._lock:
            if not self._available or self._cmd_spotter is None:
                return 0, None, None
            return self._version, self._cmd_spotter, self._cmd_spotter.create_stream()

    def feed(self, spotter: Any, stream: Any, pcm16: bytes, sample_rate: int = 16000) -> str:
        """喂入 PCM16 字节块，命中则返回唤醒词文本，否则返回空串。"""
        if spotter is None or stream is None or len(pcm16) < 2:
            return ""
        n = len(pcm16) // 2
        samples = np.frombuffer(pcm16[: n * 2], dtype=np.int16).astype(np.float32) * (1.0 / 32768.0)
        stream.accept_waveform(sample_rate, samples)
        hit = ""
        while spotter.is_ready(stream):
            spotter.decode_stream(stream)
            res = spotter.get_result(stream)
            if res:
                hit = res.strip()
                spotter.reset_stream(stream)
                break
        return hit


def pcm16_rms(pcm16: bytes) -> float:
    n = len(pcm16) // 2
    if n <= 0:
        return 0.0
    arr = np.frombuffer(pcm16[: n * 2], dtype=np.int16).astype(np.float32)
    return float(math.sqrt(float(np.mean(arr * arr))))


class StandbySilenceGate:
    """KWS 待命静音门控：长时间安静时跳过 ONNX 推理，有声瞬间连同 pre-roll 恢复，避免吞掉首字。"""

    def __init__(
        self,
        sample_rate: int = 16000,
        min_rms: float = 120.0,
        hangover_s: float = 1.5,
        preroll_s: float = 0.4,
    ):
        self.sample_rate = max(8000, int(sample_rate))
        self.min_rms = max(0.0, float(min_rms))
        self.hangover_ms = max(200.0, float(hangover_s) * 1000.0)
        self.preroll_bytes = int(self.sample_rate * 2 * max(0.0, float(preroll_s)))
        self._active = True
        self._silent_ms = 0.0
        self._preroll: collections.deque[bytes] = collections.deque()
        self._preroll_size = 0

    def reset(self) -> None:
        self._active = True
        self._silent_ms = 0.0
        self._preroll.clear()
        self._preroll_size = 0

    def _push_preroll(self, chunk: bytes) -> None:
        if self.preroll_bytes <= 0:
            return
        self._preroll.append(chunk)
        self._preroll_size += len(chunk)
        while self._preroll_size > self.preroll_bytes and len(self._preroll) > 1:
            old = self._preroll.popleft()
            self._preroll_size -= len(old)

    def filter(self, pcm16: bytes) -> tuple[bytes, bool]:
        """返回 (应喂给 KWS 的 PCM 字节, 是否刚进入休眠需要 reset_stream)。"""
        if len(pcm16) < 2:
            return b"", False
        if self.min_rms <= 0.0:
            return pcm16, False

        dur_ms = (len(pcm16) // 2) * 1000.0 / self.sample_rate
        rms = pcm16_rms(pcm16)

        if rms >= self.min_rms:
            self._silent_ms = 0.0
            if not self._active:
                self._active = True
                if self._preroll:
                    merged = b"".join(self._preroll) + pcm16
                    self._preroll.clear()
                    self._preroll_size = 0
                    return merged, False
            return pcm16, False

        if self._active:
            self._silent_ms += dur_ms
            if self._silent_ms >= self.hangover_ms:
                self._active = False
                self._preroll.clear()
                self._preroll_size = 0
                self._push_preroll(pcm16)
                return b"", True
            return pcm16, False

        self._push_preroll(pcm16)
        return b"", False


class AdaptiveSpeechVad:
    """唤醒后免按键指令录制的自适应能量端点检测器（16kHz PCM16）。"""

    def __init__(
        self,
        sample_rate: int = 16000,
        timeout_s: float = 15.0,
        silence_end_s: float = 1.2,
        max_utterance_s: float = 12.0,
        min_speech_rms: float = 350.0,
        pre_roll_s: float = 0.6,
        onset_ms: float = 100.0,
    ):
        self.sample_rate = sample_rate
        self.timeout_s = max(3.0, float(timeout_s))
        self.silence_end_s = max(0.5, float(silence_end_s))
        self.max_utterance_s = max(3.0, float(max_utterance_s))
        self.min_speech_rms = max(120.0, float(min_speech_rms))
        self.pre_roll_bytes = int(sample_rate * 2 * pre_roll_s)
        self.onset_ms = max(60.0, float(onset_ms))

        self._noise_floor = 180.0
        self._pre_roll: collections.deque[bytes] = collections.deque()
        self._pre_roll_size = 0
        self._speech_buf = bytearray()
        self._speaking = False
        self._onset_ms = 0.0
        self._silence_ms = 0.0
        self._wait_ms = 0.0
        self._speech_ms = 0.0
        self._speech_peak_rms = 0.0

    def reset(self, timeout_s: float | None = None) -> None:
        if timeout_s is not None:
            self.timeout_s = max(3.0, float(timeout_s))
        self._pre_roll.clear()
        self._pre_roll_size = 0
        self._speech_buf.clear()
        self._speaking = False
        self._onset_ms = 0.0
        self._silence_ms = 0.0
        self._wait_ms = 0.0
        self._speech_ms = 0.0
        self._speech_peak_rms = 0.0

    def _push_preroll(self, chunk: bytes) -> None:
        self._pre_roll.append(chunk)
        self._pre_roll_size += len(chunk)
        while self._pre_roll_size > self.pre_roll_bytes and len(self._pre_roll) > 1:
            old = self._pre_roll.popleft()
            self._pre_roll_size -= len(old)

    def feed(self, pcm16: bytes) -> tuple[str, bytes]:
        """喂入一段 PCM16。返回事件：
        - ('idle', b'')
        - ('speech_start', b'')
        - ('speech_end', full_pcm16)
        - ('timeout', b'')
        """
        if len(pcm16) < 2:
            return "idle", b""
        dur_ms = (len(pcm16) // 2) * 1000.0 / self.sample_rate
        rms = pcm16_rms(pcm16)
        start_thresh = max(self.min_speech_rms, self._noise_floor * 2.2)

        if not self._speaking:
            self._wait_ms += dur_ms
            self._push_preroll(pcm16)
            if rms >= start_thresh:
                self._onset_ms += dur_ms
                if self._onset_ms >= self.onset_ms:
                    self._speaking = True
                    self._silence_ms = 0.0
                    self._speech_ms = self._onset_ms
                    self._speech_peak_rms = rms
                    self._speech_buf.clear()
                    for seg in self._pre_roll:
                        self._speech_buf.extend(seg)
                    self._pre_roll.clear()
                    self._pre_roll_size = 0
                    return "speech_start", b""
            else:
                self._onset_ms = 0.0
                # 安静帧平滑更新背景底噪，限制范围避免极端噪音锁死
                alpha = 0.08
                self._noise_floor = min(
                    1200.0,
                    max(80.0, self._noise_floor * (1.0 - alpha) + rms * alpha),
                )
            if self._wait_ms >= self.timeout_s * 1000.0:
                self.reset()
                return "timeout", b""
            return "idle", b""

        # 已处于说话中：追踪峰值并在低谷帧缓慢跟进上升底噪，防止车端电机噪声导致拖满 max_utterance_s
        self._speech_buf.extend(pcm16)
        self._speech_ms += dur_ms
        if rms > self._speech_peak_rms:
            self._speech_peak_rms = rms
        elif rms < self._speech_peak_rms * 0.45:
            # 说话间隙的低谷帧如果持续高于原底噪（如车刚启动），缓慢抬升底噪估计使句尾能正常收尾
            if rms > self._noise_floor:
                self._noise_floor = min(1200.0, self._noise_floor * 0.94 + rms * 0.06)
            else:
                self._noise_floor = max(80.0, self._noise_floor * 0.97 + rms * 0.03)

        peak_rel = min(self._speech_peak_rms * 0.22, max(1200.0, self._noise_floor * 2.8))
        keep_thresh = max(self.min_speech_rms * 0.65, self._noise_floor * 1.55, peak_rel)
        if rms >= keep_thresh:
            self._silence_ms = 0.0
        else:
            self._silence_ms += dur_ms

        if self._silence_ms >= self.silence_end_s * 1000.0 or self._speech_ms >= self.max_utterance_s * 1000.0:
            data = bytes(self._speech_buf)
            self.reset()
            return "speech_end", data
        return "idle", b""
