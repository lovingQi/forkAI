"""WS 路由（对齐 index.ts upgrade 处理）。

- /ws/events：事件通道；客户端可发 {"type":"auth","pairToken":...} 绑定 clientId。
- /ws/high、/ws/low：连 jarvis ws://.../ws/high|low 双向管道——
  仅把下游数据转发给客户端（客户端上行消息不转发），任一侧关闭则两侧都关。
"""
import asyncio
import json
import time

import websockets
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..events import EventSock

router = APIRouter()


def _jarvis_ws_url(cfg: dict, kind: str) -> str:
    base = cfg["jarvis"]["baseUrl"]
    if base.startswith("http"):
        base = "ws" + base[4:]
    return f"{base.rstrip('/')}/ws/{kind}"


def _loopback(url: str) -> bool:
    u = (url or "").lower()
    return "127.0.0.1" in u or "localhost" in u or "[::1]" in u


@router.websocket("/ws/events")
async def ws_events(ws: WebSocket):
    await ws.accept()
    sock = EventSock(ws)
    ws.app.state.bus.add(sock)
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if isinstance(msg, dict) and msg.get("type") == "auth" and msg.get("pairToken"):
                rec = ws.app.state.sessions.resolve_token(str(msg["pairToken"]))
                if rec:
                    sock.client_id = rec["clientId"]
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        ws.app.state.bus.remove(sock)


async def _connect_upstream(url: str):
    kwargs = {}
    if _loopback(url):
        kwargs["proxy"] = None
    try:
        return await websockets.connect(url, **kwargs)
    except TypeError:
        return await websockets.connect(url)


_WS_EOF = object()
_DEFAULT_LASER_INTERVAL_S = 0.25
_MIN_LASER_INTERVAL_S = 0.05
_MAX_LASER_INTERVAL_S = 2.0


def _skip_json_string(s: str, start: int) -> int:
    """给定起始双引号索引 start，返回结束双引号之后的位置；非法返回 -1。"""
    n = len(s)
    pos = start + 1
    while pos < n:
        q = s.find('"', pos)
        if q < 0:
            return -1
        # 统计紧邻的反斜杠数量，偶数个表示未被转义
        bs = 0
        k = q - 1
        while k >= start + 1 and s[k] == "\\":
            bs += 1
            k -= 1
        if bs % 2 == 0:
            return q + 1
        pos = q + 1
    return -1


def _strip_laser_data_slow(msg: str) -> str:
    try:
        obj = json.loads(msg)
    except Exception:
        return msg
    if not isinstance(obj, dict) or "laser_data" not in obj:
        return msg
    obj.pop("laser_data", None)
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _strip_laser_data(msg: str) -> str:
    """快速剔除顶层 "laser_data" 字段，避免对数十 KB 点云字符串反复 json.loads/dumps。"""
    key = '"laser_data"'
    key_idx = msg.find(key)
    if key_idx < 0:
        return msg
    n = len(msg)
    # 检查 key 之前的非空白字符必须是 '{' 或 ','
    prev = key_idx - 1
    while prev >= 0 and msg[prev] in " \t\r\n":
        prev -= 1
    if prev < 0 or msg[prev] not in "{,":
        return _strip_laser_data_slow(msg)

    # 跳过 key 后的空白和 ':'
    i = key_idx + len(key)
    while i < n and msg[i] in " \t\r\n":
        i += 1
    if i >= n or msg[i] != ":":
        return _strip_laser_data_slow(msg)
    i += 1
    while i < n and msg[i] in " \t\r\n":
        i += 1
    if i >= n:
        return _strip_laser_data_slow(msg)

    # 仅快路径处理常见对象/数组/null 值；其余情况回退标准解析
    ch = msg[i]
    if ch in "{[":
        depth = 0
        pos = i
        while pos < n:
            c = msg[pos]
            if c == '"':
                nxt = _skip_json_string(msg, pos)
                if nxt < 0:
                    return _strip_laser_data_slow(msg)
                pos = nxt
                continue
            if c == "{" or c == "[":
                depth += 1
            elif c == "}" or c == "]":
                depth -= 1
                if depth == 0:
                    val_end = pos + 1
                    break
            pos += 1
        else:
            return _strip_laser_data_slow(msg)
    elif msg.startswith("null", i):
        val_end = i + 4
    else:
        return _strip_laser_data_slow(msg)

    # 拼接剩余片段并保持合法 JSON 逗号
    nxt = val_end
    while nxt < n and msg[nxt] in " \t\r\n":
        nxt += 1
    if msg[prev] == ",":
        return msg[:prev] + msg[val_end:]
    if nxt < n and msg[nxt] == ",":
        return msg[:key_idx] + msg[nxt + 1:]
    return msg[:key_idx] + msg[val_end:]


def _clamp_laser_interval(ms_val) -> float:
    try:
        sec = float(ms_val) / 1000.0
    except (TypeError, ValueError):
        return _DEFAULT_LASER_INTERVAL_S
    if sec <= 0:
        return 0.0
    return max(_MIN_LASER_INTERVAL_S, min(_MAX_LASER_INTERVAL_S, sec))


class _WsSub:
    __slots__ = ("queue", "want_laser", "laser_interval_s", "last_laser_sent")

    def __init__(self, maxsize: int, want_laser: bool = True, laser_interval_s: float = _DEFAULT_LASER_INTERVAL_S):
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self.want_laser = want_laser
        self.laser_interval_s = laser_interval_s
        self.last_laser_sent = 0.0

    def push(self, item, drop_oldest: bool) -> None:
        if item is _WS_EOF:
            while self.queue.full():
                try:
                    self.queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
            try:
                self.queue.put_nowait(_WS_EOF)
            except asyncio.QueueFull:
                pass
            return
        if self.queue.full() and drop_oldest:
            try:
                self.queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            self.queue.put_nowait(item)
        except asyncio.QueueFull:
            pass


class _JarvisWsHub:
    """共享单条车端 /ws/high 或 /ws/low 上游连接，向多个客户端扇出，并支持按需剥离 laser_data。"""

    def __init__(self, kind: str, url: str):
        self.kind = kind
        self.url = url
        self._subs: set[_WsSub] = set()
        self._upstream = None
        self._task: asyncio.Task | None = None
        self._ready: asyncio.Event | None = None
        self._connect_ok = False
        self._lock = asyncio.Lock()

    async def subscribe(self, want_laser: bool = True, laser_interval_s: float = _DEFAULT_LASER_INTERVAL_S) -> _WsSub | None:
        sub = _WsSub(
            maxsize=4 if self.kind == "high" else 16,
            want_laser=want_laser,
            laser_interval_s=laser_interval_s,
        )
        async with self._lock:
            need_start = self._task is None or self._task.done()
            if need_start:
                self._ready = asyncio.Event()
                self._connect_ok = False
                self._subs.add(sub)
                self._task = asyncio.create_task(self._run())
                ready = self._ready
            else:
                self._subs.add(sub)
                ready = self._ready
        if ready is not None:
            await ready.wait()
        if not self._connect_ok:
            await self.unsubscribe(sub)
            return None
        return sub

    async def unsubscribe(self, sub: _WsSub) -> None:
        task_to_cancel = None
        upstream_to_close = None
        async with self._lock:
            self._subs.discard(sub)
            if not self._subs:
                task_to_cancel = self._task
                upstream_to_close = self._upstream
                self._task = None
                self._upstream = None
        if upstream_to_close is not None:
            try:
                await upstream_to_close.close()
            except Exception:
                pass
        if task_to_cancel is not None and not task_to_cancel.done():
            task_to_cancel.cancel()
            try:
                await task_to_cancel
            except (asyncio.CancelledError, Exception):
                pass

    async def close(self) -> None:
        async with self._lock:
            subs = list(self._subs)
            self._subs.clear()
            task = self._task
            upstream = self._upstream
            self._task = None
            self._upstream = None
        for s in subs:
            s.push(_WS_EOF, drop_oldest=True)
        if upstream is not None:
            try:
                await upstream.close()
            except Exception:
                pass
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    async def _run(self) -> None:
        drop_oldest = self.kind == "high"
        try:
            upstream = await _connect_upstream(self.url)
        except Exception:
            self._connect_ok = False
            if self._ready is not None:
                self._ready.set()
            return
        self._upstream = upstream
        self._connect_ok = True
        if self._ready is not None:
            self._ready.set()
        try:
            async for msg in upstream:
                subs = tuple(self._subs)
                if not subs:
                    break
                stripped: str | None = None
                now = time.monotonic() if self.kind == "high" else 0.0
                for s in subs:
                    if self.kind == "high" and isinstance(msg, str):
                        send_laser = s.want_laser and (
                            s.laser_interval_s <= 0.0 or (now - s.last_laser_sent) >= s.laser_interval_s
                        )
                        if send_laser:
                            s.last_laser_sent = now
                            s.push(msg, drop_oldest=drop_oldest)
                        else:
                            if stripped is None:
                                stripped = _strip_laser_data(msg)
                            s.push(stripped, drop_oldest=drop_oldest)
                    else:
                        s.push(msg, drop_oldest=drop_oldest)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass
        finally:
            try:
                await upstream.close()
            except Exception:
                pass
            async with self._lock:
                if self._upstream is upstream:
                    self._upstream = None
                subs = list(self._subs)
                self._subs.clear()
            for s in subs:
                s.push(_WS_EOF, drop_oldest=True)


def _get_hub(app, kind: str) -> _JarvisWsHub:
    hubs: dict[str, _JarvisWsHub] | None = getattr(app.state, "jarvis_ws_hubs", None)
    if hubs is None:
        hubs = {}
        app.state.jarvis_ws_hubs = hubs
    url = _jarvis_ws_url(app.state.cfg, kind)
    hub = hubs.get(kind)
    if hub is None or hub.url != url:
        hub = _JarvisWsHub(kind, url)
        hubs[kind] = hub
    return hub


async def close_jarvis_ws_hubs(app) -> None:
    hubs: dict[str, _JarvisWsHub] | None = getattr(app.state, "jarvis_ws_hubs", None)
    if not hubs:
        return
    for hub in list(hubs.values()):
        await hub.close()
    hubs.clear()


async def _queue_to_client(client: WebSocket, sub: _WsSub) -> None:
    while True:
        msg = await sub.queue.get()
        if msg is _WS_EOF:
            return
        if isinstance(msg, bytes):
            await client.send_bytes(msg)
        else:
            await client.send_text(msg)


async def _client_reader(client: WebSocket, sub: _WsSub, kind: str) -> None:
    # TS 版不转发客户端上行数据；允许 /ws/high 客户端发 {"laser": true|false} 动态开关激光点云下发
    while True:
        ev = await client.receive()
        if ev.get("type") == "websocket.disconnect":
            return
        if kind == "high":
            raw = ev.get("text")
            if raw and "laser" in raw:
                try:
                    data = json.loads(raw)
                except Exception:
                    continue
                if isinstance(data, dict):
                    if "laser_interval_ms" in data:
                        sub.laser_interval_s = _clamp_laser_interval(data["laser_interval_ms"])
                    if "laser" in data:
                        want = bool(data["laser"])
                        if want and not sub.want_laser:
                            sub.last_laser_sent = 0.0
                        sub.want_laser = want


async def _pipe_jarvis(client: WebSocket, kind: str) -> None:
    await client.accept()
    want_laser = True
    laser_interval_s = _DEFAULT_LASER_INTERVAL_S
    if kind == "high":
        q_laser = str(client.query_params.get("laser", "")).strip().lower()
        if q_laser in ("0", "false", "no", "off"):
            want_laser = False
        q_ms = client.query_params.get("laser_ms")
        if q_ms is not None:
            laser_interval_s = _clamp_laser_interval(q_ms)
    hub = _get_hub(client.app, kind)
    sub = await hub.subscribe(want_laser=want_laser, laser_interval_s=laser_interval_s)
    if sub is None:
        try:
            await client.close()
        except Exception:
            pass
        return
    try:
        tasks = [
            asyncio.ensure_future(_queue_to_client(client, sub)),
            asyncio.ensure_future(_client_reader(client, sub, kind)),
        ]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for t in pending:
            t.cancel()
        for t in done:
            t.exception() if not t.cancelled() else None
    except Exception:
        pass
    finally:
        await hub.unsubscribe(sub)
        try:
            await client.close()
        except Exception:
            pass


@router.websocket("/ws/high")
async def ws_high(ws: WebSocket):
    await _pipe_jarvis(ws, "high")


@router.websocket("/ws/low")
async def ws_low(ws: WebSocket):
    await _pipe_jarvis(ws, "low")


@router.websocket("/ws/console/pallet-camera")
async def ws_pallet_camera(ws: WebSocket):
    """栈板识别第一视角实时画面通道（按需懒启动 ROS 相机订阅 / 开发机 Mock 帧）。"""
    await ws.accept()
    try:
        raw = await asyncio.wait_for(ws.receive_text(), 5)
        msg = json.loads(raw)
        rec = (
            ws.app.state.sessions.resolve_token(str((msg or {}).get("pairToken") or ""))
            if isinstance(msg, dict)
            else None
        )
        if not rec:
            await ws.close(code=4401)
            return
    except Exception:
        await ws.close(code=4401)
        return

    svc = getattr(ws.app.state, "pallet_camera", None)
    if svc is None:
        await ws.close(code=1011)
        return

    init_mode = str(ws.query_params.get("mode") or (msg.get("mode") if isinstance(msg, dict) else "rgb") or "rgb")
    sub = await svc.subscribe(init_mode)

    async def writer():
        while True:
            item = await sub.queue.get()
            if isinstance(item, bytes):
                await ws.send_bytes(item)
            elif isinstance(item, dict):
                await ws.send_text(json.dumps(item, ensure_ascii=False, separators=(",", ":")))

    async def reader():
        while True:
            ev = await ws.receive()
            if ev.get("type") == "websocket.disconnect":
                return
            txt = ev.get("text")
            if not txt:
                continue
            try:
                data = json.loads(txt)
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            if data.get("type") == "mode" and data.get("mode") in ("rgb", "depth", "detect"):
                await svc.set_mode(str(data["mode"]))
            elif data.get("type") == "ping":
                await ws.send_text('{"type":"pong"}')

    try:
        tasks = [asyncio.ensure_future(writer()), asyncio.ensure_future(reader())]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            if not task.cancelled():
                task.exception()
    except Exception:
        pass
    finally:
        await svc.unsubscribe(sub)
        try:
            await ws.close()
        except Exception:
            pass


@router.websocket("/ws/mapping/tasks/{task_id}/live")
async def ws_mapping_live(ws: WebSocket, task_id: str):
    await ws.accept()
    try:
        raw = await asyncio.wait_for(ws.receive_text(), 5)
        msg = json.loads(raw)
        rec = ws.app.state.sessions.resolve_token(str((msg or {}).get("pairToken") or "")) if isinstance(msg, dict) else None
        if not rec:
            await ws.close(code=4401)
            return
    except Exception:
        await ws.close(code=4401)
        return
    base = str((ws.app.state.cfg.get("mapping") or {}).get("baseUrl") or "")
    if base.startswith("https://"):
        upstream_url = "wss://" + base[len("https://"):]
    elif base.startswith("http://"):
        upstream_url = "ws://" + base[len("http://"):]
    else:
        await ws.close()
        return
    upstream_url = upstream_url.rstrip("/") + f"/api/v1/mapping/tasks/{task_id}/live"
    try:
        kwargs = {"proxy": None} if _loopback(upstream_url) else {}
        try:
            upstream = await websockets.connect(upstream_url, **kwargs)
        except TypeError:
            upstream = await websockets.connect(upstream_url)
    except Exception:
        await ws.close()
        return

    async def upstream_to_client():
        async for msg in upstream:
            if isinstance(msg, bytes):
                await ws.send_bytes(msg)
            else:
                await ws.send_text(msg)

    async def discard_client():
        while True:
            await ws.receive()

    try:
        tasks = [asyncio.ensure_future(upstream_to_client()), asyncio.ensure_future(discard_client())]
        _done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
    except Exception:
        pass
    finally:
        try:
            await upstream.close()
        except Exception:
            pass
        try:
            await ws.close()
        except Exception:
            pass
