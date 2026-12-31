"""JarvisClient：HTTP 代理 jarvis 车端（对齐 jarvis.ts，httpx.AsyncClient 实现）。

- get_state/get_map/get_params：非 2xx 或网络异常抛 JarvisError("jarvis state 500" 风格)。
- control：任何 HTTP 状态都尝试解析 JSON 返回（TS 版不抛错）；仅网络异常抛 JarvisError。
"""
import asyncio
import time

import httpx

from ..config import now_ms
from .station_names import extract_dock_names, extract_path_point_names, extract_path_point_poses

_MAP_NAMES_TTL_S = 60.0


def _loopback(url: str) -> bool:
    u = (url or "").lower()
    return "127.0.0.1" in u or "localhost" in u or "[::1]" in u


class JarvisError(Exception):
    pass


class JarvisClient:
    def __init__(self, cfg: dict):
        self._base = cfg["jarvis"]["baseUrl"].rstrip("/")
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=3.0),
            trust_env=not _loopback(self._base),
        )
        self._map_names: list[str] | None = None
        self._map_names_at = 0.0
        self._dock_names: list[str] | None = None
        self._dock_names_at = 0.0
        self._map_poses: dict | None = None
        self._map_poses_at = 0.0
        self._map_cache_gen = 0
        self._last_state_map_name = ""
        self.last_fork_info: dict | None = None
        self._state_cache: dict | None = None
        self._state_cache_at = 0.0
        self._state_inflight: asyncio.Future | None = None
        self._charging_since_ms: int | None = None

    def observe_charging_state(self, state: dict | None) -> None:
        """记录进入/退出充电态的时间戳（由 StateObserver 轮询与 get_state 共同驱动）。"""
        if not isinstance(state, dict):
            return
        if "charing" in state:
            charging = bool(state.get("charing"))
        elif "charging" in state:
            charging = bool(state.get("charging"))
        else:
            return
        if charging:
            if self._charging_since_ms is None:
                self._charging_since_ms = now_ms()
        else:
            self._charging_since_ms = None

    def charging_duration_ms(self, state: dict | None = None) -> int | None:
        """返回当前连续充电时长（ms）；未在充电时返回 None。"""
        if isinstance(state, dict):
            self.observe_charging_state(state)
        if self._charging_since_ms is None:
            return None
        return max(0, now_ms() - self._charging_since_ms)

    def _url(self, path: str) -> str:
        return f"{self._base}{path}"

    async def _get(self, path: str, label: str):
        try:
            res = await self._client.get(self._url(path))
        except httpx.HTTPError as e:
            raise JarvisError(str(e) or f"jarvis {label} unreachable") from e
        if not 200 <= res.status_code < 300:
            raise JarvisError(f"jarvis {label} {res.status_code}")
        return res.json()

    async def get_state(self, max_age_s: float = 0.0):
        if max_age_s > 0.0 and self._state_cache is not None:
            if (time.monotonic() - self._state_cache_at) <= max_age_s:
                return self._state_cache
        inflight = self._state_inflight
        if inflight is not None and not inflight.done():
            return await asyncio.shield(inflight)
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._state_inflight = fut
        try:
            state = await self._get("/api/state", "state")
            if isinstance(state, dict):
                self._state_cache = state
                self._state_cache_at = time.monotonic()
                self.observe_charging_state(state)
                fi = state.get("fork_info")
                if isinstance(fi, dict):
                    self.last_fork_info = dict(fi)
                mname = str(state.get("map_name") or "").strip()
                if mname:
                    if self._last_state_map_name and mname != self._last_state_map_name:
                        self.invalidate_map_cache()
                    self._last_state_map_name = mname
            if not fut.done():
                fut.set_result(state)
            return state
        except BaseException as exc:
            if not fut.done():
                fut.set_exception(exc)
                # 防止无其他等待者时触发 Future exception was never retrieved
                fut.exception()
            raise
        finally:
            if self._state_inflight is fut:
                self._state_inflight = None

    def invalidate_map_cache(self) -> None:
        """切图或编辑当前地图重载后立即失效站点名与坐标缓存。"""
        self._map_cache_gen += 1
        self._map_names = None
        self._map_names_at = 0.0
        self._dock_names = None
        self._dock_names_at = 0.0
        self._map_poses = None
        self._map_poses_at = 0.0

    async def get_map(self):
        return await self._get("/api/map", "map")

    async def get_localization_state(self, refresh: bool = False):
        suffix = "?refresh=1" if refresh else ""
        return await self._get(f"/api/localization/state{suffix}", "localization_state")

    async def path_point_names(self) -> list[str]:
        """缓存地图 PathPoint 名；取图失败时返回上次成功结果或空列表。"""
        now = time.monotonic()
        if self._map_names is not None and (now - self._map_names_at) < _MAP_NAMES_TTL_S:
            return self._map_names
        gen = self._map_cache_gen
        try:
            raw_map = await self.get_map()
            names = extract_path_point_names(raw_map)
            docks = extract_dock_names(raw_map)
            if self._map_cache_gen == gen:
                self._map_names = names
                self._map_names_at = time.monotonic()
                self._dock_names = docks
                self._dock_names_at = self._map_names_at
            return names
        except Exception:
            return list(self._map_names or [])

    async def dock_names(self) -> list[str]:
        """缓存地图 Dock（充电桩）名；取图失败时返回上次成功结果或空列表。"""
        now = time.monotonic()
        if self._dock_names is not None and (now - self._dock_names_at) < _MAP_NAMES_TTL_S:
            return self._dock_names
        gen = self._map_cache_gen
        try:
            raw_map = await self.get_map()
            names = extract_path_point_names(raw_map)
            docks = extract_dock_names(raw_map)
            if self._map_cache_gen == gen:
                self._map_names = names
                self._map_names_at = time.monotonic()
                self._dock_names = docks
                self._dock_names_at = self._map_names_at
            return docks
        except Exception:
            return list(self._dock_names or [])

    async def path_point_poses(self) -> dict:
        """缓存地图 PathPoint 坐标 {名称: (x_mm, y_mm, yaw_deg)}；失败时返回上次结果或空字典。"""
        now = time.monotonic()
        if self._map_poses is not None and (now - self._map_poses_at) < _MAP_NAMES_TTL_S:
            return self._map_poses
        gen = self._map_cache_gen
        try:
            poses = extract_path_point_poses(await self.get_map())
            if self._map_cache_gen == gen:
                self._map_poses = poses
                self._map_poses_at = time.monotonic()
            return poses
        except Exception:
            return dict(self._map_poses or [])

    async def get_params(self):
        return await self._get("/api/params", "params")

    async def get_calibration_status(self):
        return await self._get("/api/calibration/status", "calibration_status")

    async def post_calibration(self, action: str, payload: dict | None = None, timeout: float | None = None):
        self._state_cache_at = 0.0
        try:
            kwargs: dict = {"json": payload or {}}
            if timeout is not None:
                kwargs["timeout"] = timeout
            res = await self._client.post(self._url(f"/api/calibration/{action}"), **kwargs)
        except httpx.HTTPError as e:
            raise JarvisError(str(e) or f"jarvis calibration {action} unreachable") from e
        try:
            return res.json()
        except Exception:
            return {}

    async def post_config(self, data: dict):
        """POST /api/config。车端 avoid 段是整段覆盖，调用方需提交合并后的整段。"""
        self._state_cache_at = 0.0
        try:
            res = await self._client.post(self._url("/api/config"), json=data or {})
        except httpx.HTTPError as e:
            raise JarvisError(str(e) or "jarvis config unreachable") from e
        try:
            return res.json()
        except Exception:
            return {}

    async def control(self, action: str, payload: dict | None = None, timeout: float | None = None):
        # 高频点动/体感 drive 不清空状态缓存，避免 200ms 心跳把 max_age_s=0.4 缓存打穿导致额外 RTT
        if action != "drive":
            self._state_cache_at = 0.0
        try:
            kwargs: dict = {"json": payload or {}}
            if timeout is not None:
                kwargs["timeout"] = timeout
            res = await self._client.post(self._url(f"/api/control/{action}"), **kwargs)
        except httpx.HTTPError as e:
            raise JarvisError(str(e) or f"jarvis control {action} unreachable") from e
        try:
            return res.json()
        except Exception:
            return {}

    async def start_route(self, route: dict):
        """下发内联路线（JWebService::SchedulerThis）。

        POST /api/control/scheduler（src/service/JWebHttpServer.cpp:62 注册，
        :192 分发；JWebService.cpp:786-793：取 body.name → json["routes"]=name
        → mRoutes->Start(json)）。body 结构：{"name":..., "content":{"a":{cmd,...}}}
        （JRoutes::Start(JArg) 读 routes/key/id/content，JRoutes.h:45 注释；
        GetRKICFromArg 键名经 libgrm 反汇编确认）。
        备选：/api/control/routes 命名路线（body: routes/key/id）。
        """
        return await self.control("scheduler", route)

    async def close(self) -> None:
        await self._client.aclose()
