"""WS 路由（对齐 index.ts upgrade 处理）。

- /ws/events：事件通道；客户端可发 {"type":"auth","pairToken":...} 绑定 clientId。
- /ws/high、/ws/low：连 jarvis ws://.../ws/high|low 双向管道——
  仅把下游数据转发给客户端（客户端上行消息不转发），任一侧关闭则两侧都关。
"""
import asyncio
import json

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


def _strip_laser_data(msg: str) -> str:
    if '"laser_data"' not in msg:
        return msg
    try:
        obj = json.loads(msg)
    except Exception:
        return msg
    if not isinstance(obj, dict) or "laser_data" not in obj:
        return msg
    obj.pop("laser_data", None)
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


class _WsSub:
    __slots__ = ("queue", "want_laser")

    def __init__(self, maxsize: int, want_laser: bool = True):
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self.want_laser = want_laser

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

    async def subscribe(self, want_laser: bool = True) -> _WsSub | None:
        sub = _WsSub(maxsize=4 if self.kind == "high" else 16, want_laser=want_laser)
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
                for s in subs:
                    if self.kind == "high" and not s.want_laser and isinstance(msg, str):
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
                if isinstance(data, dict) and "laser" in data:
                    sub.want_laser = bool(data["laser"])


async def _pipe_jarvis(client: WebSocket, kind: str) -> None:
    await client.accept()
    want_laser = True
    if kind == "high":
        q_laser = str(client.query_params.get("laser", "")).strip().lower()
        if q_laser in ("0", "false", "no", "off"):
            want_laser = False
    hub = _get_hub(client.app, kind)
    sub = await hub.subscribe(want_laser=want_laser)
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
