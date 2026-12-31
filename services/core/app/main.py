"""FastAPI 入口（对齐 voice-gateway src/index.ts）。

- CORS 全开；挂载 pair/site/voice/robot 路由与 WS 路由
- 静态托管 apps/web/dist（目录不存在时跳过）
- 401 统一返回 {"succeed":false,"error":"unpaired"}
- 启动日志：[forkai-core] http://host:port vehicle=xxx jarvis=xxx
"""
import asyncio
from pathlib import Path

import httpx

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .api import routes_calibration, routes_console, routes_flows, routes_history, routes_hmi, routes_jarvis_mapping, routes_mapping, routes_pair, routes_robot, routes_site, routes_trace, routes_voice, ws_proxy
from .api.deps import LocalOnlyError, UnpairedError
from .config import load_config
from .console.calibration_service import CalibrationService
from .console.controller import ConsoleController
from .console.pallet_camera import PalletCameraService
from .console.params_service import ParamsService
from .console.store import ConsoleStore
from .events import EventBus
from .executor import IntentExecutor
from .hmi.history import FlowHistory
from .hmi.maps import TraverseMapDeployService, VehicleMapService
from .hmi.network import NetworkService
from .hmi.point_profiles import PointProfileStore
from .hmi.store import HmiStore
from .speak import load_overrides
from .jarvis.client import JarvisClient
from .nlu.llm import LLMClient
from .safety.alarm_monitor import AlarmMonitor
from .safety.driver_direct import DirectDriverMonitor
from .safety.watchdog import MotionWatchdog
from .session.manager import SessionManager
from .taskflow.engine import FlowEngine
from .taskflow.store import FlowStore
from .tls import TlsSidecar
from .trace_observer import StateObserver
from .tracer import Tracer
from .voice_audit import VoiceAuditLog
from .asr.cloud import close_asr_client
from .asr.kws import KwsManager
from .g2a import close_g2a_client
from .tts.cloud import close_client as close_tts_cloud
from .tts.prewarm import attach_prewarm_state, start_prewarm, stop_prewarm

cfg = load_config()

app = FastAPI(title="forkai-core")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

bus = EventBus()
sessions = SessionManager(cfg)
jarvis = JarvisClient(cfg)
_drive = cfg.get("drive") or {}
def _on_watchdog_stop() -> None:
    bus.broadcast("watchdog_stop", {})
    c = getattr(app.state, "console", None)
    if c is not None:
        c.on_watchdog_stop()


def _on_any_watchdog_stop(from_watchdog: bool) -> None:
    c = getattr(app.state, "console", None)
    if c is not None:
        c.on_external_stop(from_watchdog=from_watchdog)


watchdog = MotionWatchdog(
    jarvis,
    cfg["watchdogMs"],
    cfg["speed"]["max"],
    cfg["speed"]["default"],
    on_stop=_on_watchdog_stop,
    on_any_stop=_on_any_watchdog_stop,
    step=int(cfg["speed"].get("step", 100)),
    control_speed=int(_drive.get("control_speed", 50)),
    rot_mag=int(_drive.get("rot", 50)),
)
executor = IntentExecutor(cfg, sessions, jarvis, watchdog)
llm = LLMClient(cfg)
alarm_monitor = AlarmMonitor(app)
direct_driver = DirectDriverMonitor(cfg, bus)
flow_store = FlowStore()
_trace_cfg = cfg.get("trace") or {}
try:
    _trace_cap = int(_trace_cfg.get("capacity", 500))
except (TypeError, ValueError):
    _trace_cap = 500
tracer = Tracer(bus, _trace_cap)
bus.add_listener(tracer.on_bus_event)
executor.set_tracer(tracer)
executor.set_bus(bus)
flow_history = FlowHistory(cfg=cfg)
flow_engine = FlowEngine(cfg, flow_store, jarvis, bus, tracer=tracer, history=flow_history)
executor.set_flow_engine(flow_engine)
executor.set_flow_store(flow_store)
executor.set_history(flow_history)
state_observer = StateObserver(cfg, jarvis, tracer, history=flow_history, flow_engine=flow_engine)
console_store = ConsoleStore(cfg)
hmi_store = HmiStore(cfg)
kws_manager = KwsManager(cfg, hmi_store, console_store.root)
vehicle_maps = VehicleMapService(cfg)
point_profiles = PointProfileStore(cfg=cfg)
voice_audit = VoiceAuditLog(cfg=cfg)
executor.set_vehicle_maps(vehicle_maps)
executor.set_point_profiles(point_profiles)
traverse_maps = TraverseMapDeployService(cfg)
network = NetworkService(cfg, console_store.root)
load_overrides(console_store.root / "utterance_overrides.json")
console = ConsoleController(cfg, sessions, jarvis, watchdog, bus, flow_engine)
executor.set_console(console)
pallet_camera = PalletCameraService(cfg, jarvis, flow_engine)
state_observer.set_pallet_camera(pallet_camera)
flow_history.set_pallet_providers(pallet_camera=pallet_camera, diag_provider=state_observer.build_pallet_diag)
params_svc = ParamsService(cfg, jarvis, console_store, sessions, flow_engine=flow_engine)
calibration = CalibrationService(cfg, jarvis, bus, params_svc, sessions, flow_engine=flow_engine)
tls_sidecar = TlsSidecar(cfg)

app.state.cfg = cfg
app.state.bus = bus
app.state.sessions = sessions
app.state.jarvis = jarvis
app.state.watchdog = watchdog
app.state.executor = executor
app.state.llm = llm
app.state.flow_store = flow_store
app.state.flow_engine = flow_engine
app.state.tracer = tracer
app.state.console_store = console_store
app.state.hmi_store = hmi_store
app.state.kws = kws_manager
app.state.vehicle_maps = vehicle_maps
app.state.point_profiles = point_profiles
app.state.voice_audit = voice_audit
app.state.traverse_maps = traverse_maps
app.state.network = network
app.state.flow_history = flow_history
app.state.console = console
app.state.pallet_camera = pallet_camera
app.state.direct_driver = direct_driver
app.state.params_svc = params_svc
app.state.calibration = calibration
console.set_calibration(calibration)
params_svc.set_calibration(calibration)
app.state.tls = tls_sidecar
attach_prewarm_state(app)


@app.exception_handler(UnpairedError)
async def _unpaired_handler(_request, _exc):
    return JSONResponse(status_code=401, content={"succeed": False, "error": "unpaired"})


@app.exception_handler(LocalOnlyError)
async def _local_only_handler(_request, _exc):
    return JSONResponse(status_code=403, content={"succeed": False, "error": "not_local"})


@app.get("/api/health")
async def health():
    return {"ok": True, "vehicleId": cfg["vehicleId"], "watchdogMs": cfg["watchdogMs"]}


app.include_router(routes_pair.router)
app.include_router(routes_site.router)
app.include_router(routes_voice.router)
app.include_router(routes_robot.router)
app.include_router(routes_flows.router)
app.include_router(routes_trace.router)
app.include_router(routes_console.router)
app.include_router(routes_calibration.router)
app.include_router(routes_history.router)
app.include_router(routes_hmi.router)
app.include_router(routes_mapping.router)
app.include_router(routes_jarvis_mapping.router)
app.include_router(ws_proxy.router)

# 静态托管前端构建产物（对齐 index.ts express.static）
_web_dist = (Path(__file__).resolve().parent.parent.parent.parent / "apps" / "web" / "dist")
if _web_dist.is_dir():
    _index_html = _web_dist / "index.html"

    @app.get("/")
    async def _web_index():
        return FileResponse(_index_html, headers={"Cache-Control": "no-store, max-age=0"})

    app.mount("/", StaticFiles(directory=str(_web_dist), html=True), name="web")


@app.on_event("startup")
async def _startup_log():
    print(
        f"[forkai-core] http://{cfg['server']['host']}:{cfg['server']['port']} "
        f"vehicle={cfg['vehicleId']} jarvis={cfg['jarvis']['baseUrl']}"
    )
    await alarm_monitor.start()
    await direct_driver.start()
    await console.on_startup()
    await state_observer.start()
    await flow_engine.restore_snapshot()
    try:
        await asyncio.to_thread(network.restore_on_startup)
    except Exception as exc:
        print(f"[forkai-core] wifi snapshot restore failed: {exc}")
    tts_cfg = cfg.get("tts") or {}
    if tts_cfg.get("prewarm_on_startup"):
        start_prewarm(app)
    timeout = float((cfg.get("mapping") or {}).get("timeoutMs") or 30000) / 1000
    app.state.mapping_http = httpx.AsyncClient(timeout=timeout, trust_env=False)
    await tls_sidecar.start(app)


@app.on_event("shutdown")
async def _shutdown():
    await tls_sidecar.stop()
    await ws_proxy.close_jarvis_ws_hubs(app)
    client = getattr(app.state, "mapping_http", None)
    if client is not None:
        await client.aclose()
    await stop_prewarm(app)
    await console.shutdown()
    if calibration.is_busy:
        await calibration.stop("core_shutdown")
    await pallet_camera.stop()
    await state_observer.stop()
    await direct_driver.stop()
    await alarm_monitor.stop()
    await flow_engine.shutdown()
    await llm.close()
    await jarvis.close()
    await close_tts_cloud()
    await close_asr_client()
    await close_g2a_client()
