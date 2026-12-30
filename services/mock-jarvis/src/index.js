/**
 * Mock jarvis 车端（模拟真实叉车工控机上的 jarvis HTTP/WS 服务）。
 * 仅用于无实车联调 forkAI：实现 gateway 依赖的全部端点，
 * 收到 control 指令打印日志并维护内存假状态，WS 定时推假遥测。
 * 零依赖：Node 内置 http + 手写最小 WebSocket 帧编解码。
 */
import http from 'node:http'
import net from 'node:net'
import crypto from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HOST = process.env.MOCK_JARVIS_HOST || '127.0.0.1'
const PORT = Number(process.env.MOCK_JARVIS_PORT || 8080)
const __dirname = path.dirname(fileURLToPath(import.meta.url))

// 仿真专用地图目录（真车走 Jarvis 自身 /usr/local/urobot/params/map）
const MAP_DIR = process.env.MOCK_MAP_DIR
  ? path.resolve(process.env.MOCK_MAP_DIR)
  : path.join(__dirname, '../maps')
let mapData = null
let activeMapFile = 'umcl-map3.json'
let activeMapMd5 = ''

function readLocalizationMode() {
  try {
    const p = path.join(MAP_DIR, 'map_mode.json')
    if (fs.existsSync(p)) {
      const parsed = JSON.parse(fs.readFileSync(p, 'utf8'))
      if (String(parsed?.mode || '').toLowerCase() === '3d') return '3d'
    }
  } catch {
    /* ignore */
  }
  return '2d'
}

function writeLocalizationMode(mode) {
  const normalized = String(mode || '').toLowerCase()
  if (normalized !== '2d' && normalized !== '3d') return false
  try {
    const target = path.join(MAP_DIR, 'map_mode.json')
    const tmp = path.join(MAP_DIR, `.mock_map_mode_${process.pid}_${Date.now()}.json`)
    fs.writeFileSync(tmp, JSON.stringify({ mode: normalized }, null, 2) + '\n', 'utf8')
    fs.renameSync(tmp, target)
    return true
  } catch {
    return false
  }
}

const RESERVED_ASSET_IDS = new Set([
  'map.json',
  'map_mode.json',
  'mode',
  '3d',
  'publish-draft',
  'publish-3d',
  'localization-state',
  'save-index'
])
const COMPAT_3D_MAP_PREFIX = '__3d_map_2d__'

function isValidAssetId(id) {
  const s = String(id || '')
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(s)) return false
  if (s.includes('..')) return false
  const low = s.toLowerCase()
  return !RESERVED_ASSET_IDS.has(low) && !low.endsWith('.json')
}

function resolveMapEntry(name) {
  const s = String(name || '').trim()
  const low = s.toLowerCase()
  if (!s || s.length > 128 || s.startsWith('.') || low === 'map.json' || low === 'map_mode.json' || low.startsWith(COMPAT_3D_MAP_PREFIX)) {
    return { ok: false, error: 'invalid_map_name', message: '地图入口名无效' }
  }
  if (s.includes('\\') || s.includes('..')) {
    return { ok: false, error: 'invalid_map_name', message: '地图入口名无效' }
  }
  if (!s.includes('/')) {
    if (!low.endsWith('.json')) {
      return { ok: false, error: 'invalid_map_name', message: '地图文件名无效' }
    }
    const mapPath = path.join(MAP_DIR, s)
    if (!fs.existsSync(mapPath) || !fs.statSync(mapPath).isFile()) {
      return { ok: false, error: 'map_not_found', message: '目标地图文件不存在' }
    }
    return { ok: true, name: s, isPackage: false, is3dPackage: false, map2dPath: mapPath, projectPath: '' }
  }
  const parts = s.split('/')
  if (parts.length !== 2 || !isValidAssetId(parts[0]) || parts[1] !== 'project.json') {
    return { ok: false, error: 'invalid_map_name', message: '地图包入口必须为 <asset-id>/project.json' }
  }
  const pkgDir = path.join(MAP_DIR, parts[0])
  const projPath = path.join(pkgDir, 'project.json')
  if (!fs.existsSync(projPath) || !fs.statSync(projPath).isFile()) {
    return { ok: false, error: 'map_not_found', message: '目标地图包不存在' }
  }
  try {
    const proj = JSON.parse(fs.readFileSync(projPath, 'utf8'))
    if (!proj || proj.schemaVersion !== 2 || !Array.isArray(proj.representations)) {
      return { ok: false, error: 'invalid_map_file', message: '地图包 project.json 必须为有效的 schema 2 格式' }
    }
    if (proj.representations.some((r) => r && r.role === 'engine-state')) {
      return { ok: false, error: 'invalid_map_file', message: '车端运行地图包不允许包含 engine-state' }
    }
    const navRep = proj.representations.find((r) => r && r.role === 'navigation-map-2d' && typeof r.path === 'string')
    const cloudRep = proj.representations.find((r) => r && r.role === 'localization-map-3d' && typeof r.path === 'string')
    if (!navRep) {
      return { ok: false, error: 'invalid_map_file', message: '地图包缺少 navigation-map-2d 产物' }
    }
    const map2dPath = path.resolve(pkgDir, navRep.path)
    if (!map2dPath.startsWith(path.resolve(pkgDir) + path.sep) || !fs.existsSync(map2dPath)) {
      return { ok: false, error: 'invalid_map_file', message: '地图包缺少有效的 2D 导航地图文件' }
    }
    let is3dPackage = false
    let projectName = ''
    if (cloudRep) {
      const pcdPath = path.resolve(pkgDir, cloudRep.path)
      const loc = proj.localization
      projectName = typeof proj.name === 'string' ? proj.name.trim() : ''
      if (
        !projectName ||
        !pcdPath.startsWith(path.resolve(pkgDir) + path.sep) ||
        !fs.existsSync(pcdPath) ||
        !loc ||
        loc.format_version !== 13 ||
        loc.coordinate_frame !== 'map' ||
        typeof loc.map_id !== 'string' ||
        !loc.map_id.trim() ||
        !Number.isInteger(loc.version) ||
        loc.version < 1
      ) {
        return { ok: false, error: 'invalid_map_file', message: '3D 地图包缺少点云、顶层 name 或 localization 身份' }
      }
      is3dPackage = true
    }
    return {
      ok: true,
      name: s,
      isPackage: true,
      is3dPackage,
      projectName,
      map2dPath,
      projectPath: path.resolve(projPath)
    }
  } catch (e) {
    return { ok: false, error: 'invalid_map_file', message: e.message }
  }
}

function loadMapFile(name) {
  const entry = resolveMapEntry(name)
  if (!entry.ok) return entry
  try {
    const raw = fs.readFileSync(entry.map2dPath, 'utf8')
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || !parsed.Header || parsed.MapRes === undefined) {
      return { ok: false, error: 'invalid_map_file', message: '目标地图文件损坏或缺少必需字段' }
    }
    const md5 = crypto.createHash('md5').update(raw).digest('hex')
    const changed = activeMapFile !== entry.name || activeMapMd5 !== md5
    mapData = parsed
    activeMapFile = entry.name
    activeMapMd5 = md5
    console.log(`【mock车】已加载地图 ${entry.map2dPath} Header=${mapData?.Header || ''} changed=${changed}`)
    return { ok: true, name: entry.name, changed, isPackage: entry.isPackage, is3dPackage: entry.is3dPackage }
  } catch (e) {
    console.error(`【mock车】地图加载失败 ${entry.map2dPath}: ${e.message}`)
    return { ok: false, error: 'invalid_map_file', message: e.message }
  }
}

function loadInitialMapData() {
  if (process.env.MOCK_MAP_PATH) {
    const mapPath = path.resolve(process.env.MOCK_MAP_PATH)
    try {
      const raw = fs.readFileSync(mapPath, 'utf8')
      mapData = JSON.parse(raw)
      activeMapFile = path.basename(mapPath)
      activeMapMd5 = crypto.createHash('md5').update(raw).digest('hex')
      console.log(`【mock车】已加载地图 ${mapPath} Header=${mapData?.Header || ''}`)
      return
    } catch (e) {
      mapData = null
      console.error(`【mock车】地图加载失败 ${mapPath}: ${e.message}`)
      return
    }
  }
  let target = 'umcl-map3.json'
  try {
    const cfgPath = path.join(MAP_DIR, 'map.json')
    if (fs.existsSync(cfgPath)) {
      const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf8'))
      let rawName = String(cfg?.name || '').trim()
      const rawProj = String(cfg?.project || '').trim()
      if (rawName.toLowerCase().startsWith(COMPAT_3D_MAP_PREFIX) && rawName.toLowerCase().endsWith('.json')) {
        rawName = rawProj || `${rawName.slice(COMPAT_3D_MAP_PREFIX.length, -5)}/project.json`
      }
      const entry = resolveMapEntry(rawName || rawProj)
      if (entry.ok) target = entry.name
    }
  } catch {
    /* ignore */
  }
  loadMapFile(target)
}
loadInitialMapData()

let paramsInfo = {}
let paramValues = {}
function loadParams() {
  try {
    paramsInfo = JSON.parse(fs.readFileSync(path.join(__dirname, '../params/params_info.json'), 'utf8'))
    paramValues = JSON.parse(fs.readFileSync(path.join(__dirname, '../params/values.json'), 'utf8'))
    if (!paramValues.calibration || typeof paramValues.calibration !== 'object') {
      paramValues.calibration = {}
    }
    const calDefaults = {
      '0_Front': 4.1,
      '0_Back': 4.2,
      wheel_radius: 2300,
      wheel_base_K: 1190,
      wheel_base_M: 1190,
      wheel_offset_Y: 0,
      AntiClockwise_limit90_left: 0.15,
      Clockwise_limit90_right: -0.1,
      auto_cal_enable: true
    }
    for (const [k, v] of Object.entries(calDefaults)) {
      if (paramValues.calibration[k] === undefined) paramValues.calibration[k] = v
    }
    if (!paramValues.robot || typeof paramValues.robot !== 'object') paramValues.robot = {}
    if (paramValues.robot.Zero_encoder === undefined) paramValues.robot.Zero_encoder = 10897223
    if (paramValues.robot.Max_ForkDis === undefined) paramValues.robot.Max_ForkDis = 644
    if (paramValues.robot.size_zhoujk === undefined) paramValues.robot.size_zhoujk = 1190
    if (paramValues.robot.size_zhoujm === undefined) paramValues.robot.size_zhoujm = 1190
    if (!paramValues.laser || typeof paramValues.laser !== 'object') paramValues.laser = {}
    if (paramValues.laser.pos_x === undefined) paramValues.laser.pos_x = 1372
    if (paramValues.laser.pos_th === undefined) paramValues.laser.pos_th = 0
    console.log(`【mock车】已加载参数段 ${Object.keys(paramValues).join(',')}`)
  } catch (e) {
    paramsInfo = {}
    paramValues = {}
    console.error(`【mock车】参数加载失败: ${e.message}`)
  }
}
loadParams()

const TRUCK_STATES = new Set(['none', 'front', 'back', 'left', 'right', 'side', 'estop'])

function alarmOf() {
  if (!state.motor || state.truck_state === 'estop') return 'estop'
  if (state.alarm === 'lost') return 'lost'
  if (state.alarm === 'normal') {
    if (
      state.truck_state === 'front' ||
      state.truck_state === 'back' ||
      state.truck_state === 'left' ||
      state.truck_state === 'right' ||
      state.truck_state === 'side'
    ) {
      return 'stuck'
    }
  }
  return state.alarm
}

function forkInfo() {
  const info = {
    fork_height: state.fork_height,
    sub_type: 2,
    fork_up: 210,
    fork_down: 75,
    flap: true,
    ctrl_flag: true
  }
  if (!state.omitAutoMode) {
    info.auto_mode = !!state.auto_mode
  }
  if (!state.omitForkDis) {
    info.fork_cur_dis = state.fork_cur_dis
    info.fork_max_dis = state.fork_max_dis
  }
  if (!state.omitLoadState) {
    info.loaded = !!state.loaded
    info.pallet_left = !!state.pallet_left
    info.pallet_right = !!state.pallet_right
  }
  return info
}

function paramsPayload() {
  const send = {}
  for (const [section, vals] of Object.entries(paramValues)) {
    const origin = paramsInfo[section] || {}
    const sec = {}
    for (const [parameter, def] of Object.entries(vals)) {
      if (origin[parameter]) {
        sec[parameter] = { ...origin[parameter], default: def }
      } else {
        let type = 'string'
        if (typeof def === 'boolean') type = 'bool'
        else if (typeof def === 'number') type = Number.isInteger(def) ? 'int' : 'double'
        sec[parameter] = {
          default: def,
          desc: '',
          desc_zh: '',
          name: '',
          name_zh: '',
          ranges: [],
          type
        }
      }
    }
    send[section] = sec
  }
  return { params: send }
}

function isMoving() {
  const m = String(state.mode || '').toLowerCase()
  if (m && m !== 'idle' && m !== 'stop' && m !== 'stopped') return true
  if (
    Math.abs(state.vel[0] || 0) > 10 ||
    Math.abs(state.vel[1] || 0) > 10 ||
    Math.abs(state.vel[2] || 0) > 0.05
  ) {
    return true
  }
  return false
}

function applyConfig(data) {
  const cfg = data && data.data ? data.data : data || {}
  if (isMoving()) {
    for (const section of Object.keys(cfg)) {
      if (section.startsWith('laser') || section === 'avoid' || section === 'robot') {
        return { succeed: false, error: `robot is moving, cannot change safety config(${section})` }
      }
    }
  }
  for (const [section, incoming] of Object.entries(cfg)) {
    if (!paramValues[section] || !incoming || typeof incoming !== 'object') {
      return { succeed: false, error: `no found section(${section})` }
    }
    if (section === 'avoid') paramValues[section] = { ...incoming }
    else Object.assign(paramValues[section], incoming)
  }
  return { succeed: true, error: '' }
}

// ---- 内存假车况（对齐真车 /api/state 语义，依据见各注释）----
const state = {
  name: 'fork-01',
  ip: '127.0.0.1',
  robot_type: 'forklift',
  // 真车 mode = 当前 JMode 名（"Idle"/"ModeFocklift"...，JRoutes.h/JModeIdle.cpp），
  // status = "mode,子状态" 组合串（JWebService.cpp:154）
  mode: 'Idle',
  substatus: 'Idle',
  map_name: activeMapFile || 'umcl-map3.json',
  localization_mode: readLocalizationMode(),
  score: 0.98,
  battery: 87,
  charing: false,
  ctrl_mode: 0,
  safe: true,
  motor: true,
  alarm: 'normal', // normal | estop | lost | stuck
  truck_state: 'none', // none | front | back | left | right | side | estop
  omitTruckState: false,
  activeFaults: [], // [{ code, source, level, detail, ts }]
  taskError: null, // { seq, code, detail, ts, level } | null
  taskErrorSeq: 0,
  lastRouteResult: null, // { seq, routes, state, mode, ts } | null
  lastRouteSeq: 0,
  omitFaults: false,
  driverStatus: { system_status: 'Normal...', system_error_code: 0 },
  omitDriverStatus: false,
  // 与仿真地图 PathPoint p1 同坐标系（mm）；无地图时仍可用该演示位姿
  // pose[2] 为度（对齐真车 /api/state pose.th）
  pose: [-11696, -624, 90],
  // 调试用真实物理位姿（null 表示与 state.pose 一致；非空时模拟切图后上报 pose 与实际激光轮廓错位）
  true_pose: null,
  vel: [0, 0, 0],
  steer_angle: 0, // 舵轮实时转向角（度，左正右负，对齐真车 jodom_flt.wheel_angle）
  wheel_speed: 0, // 舵轮线速度（mm/s，对齐真车 jodom_flt.wheel_speed * 1000）
  omitSteer: false,
  palletDetect: null,
  palletDetectSeq: 0,
  omitPalletDetect: false,
  fork_height: 120,
  fork_cur_dis: 0,
  fork_max_dis: 640,
  omitForkDis: false,
  loaded: false,
  pallet_left: false,
  pallet_right: false,
  omitLoadState: false,
  auto_mode: true,
  omitAutoMode: false,
  input: [],
  speed: 20 // 内部用；真车 /api/state 无 speed 字段（不下发）
}

// 任务 cmd → Mode 名（jarvis 源码构造函数 JMode("...") 字面量）
const MODE_NAMES = {
  focklift: 'ModeFocklift', // src/mode/fork/JModeFocklift.cpp:8
  head: 'ModeHead',
  follow_back: 'ModeFollowBack', // JModeFollowBack.cpp:11
  get_pallet: 'ModeAutoGetPallet', // JModeAutoGetPallet.cpp:8
  charge: 'ModeCharge', // JModeFltCharge.cpp:17
  forkextend: 'ModeFockExtend',
  auto_drive: 'ModeAutoDrive', // JModeAutoDrive.cpp:8
  wait: 'Wait', // ext/grm_ext/src/task/JModeWait.cpp:11
  reset_task: 'ModeResetTask' // ext/grm_ext/src/task/JModeResetTask.cpp:11
}

// 真车 route 结束（成功/失败/中止相同）后 SetDefaultRICK：routes="TEMP_DEFAULT"、
// key="a"、mode 回默认 Mode "Idle"（libgrm 反汇编：LoopOnce 调 SetDefaultRICK）
const DEFAULT_ROUTES = { routes: 'TEMP_DEFAULT', key: 'a', id: '', status: 'running' }

let forkTimer = null
let moveTimer = null
let driveTimer = null
let headTimer = null
let waitTimer = null
let palletTimer = null
// 动画期间推给 /ws/high 的剩余路径折线；空闲为 []
let pathPointsForHigh = []
// 真车 current_routes.status 恒为 "running"（JWebService.cpp:171 硬编码）
let currentRoutes = { ...DEFAULT_ROUTES }

const MOVE_DURATION_MS = 5000
const MOVE_TICK_MS = 100
const FALLBACK_TASK_MS = 2000
// 仿真点动积分（仅 mock；真车由底盘积分，不读此逻辑）
const DRIVE_TICK_MS = 50
const HEAD_DURATION_MS = 1000
const HEAD_TICK_MS = 50
// 真车口径：trans 即线速度 mm/s（如 500=0.5m/s）；rot±50 为转向幅度
const DRIVE_ANG_AT_ROT50 = 0.5 // rad/s when |rot|=50（写入 pose 时再转为度）

function clearDriveTimer() {
  if (driveTimer) {
    clearInterval(driveTimer)
    driveTimer = null
  }
}

function clearHeadTimer() {
  if (headTimer) {
    clearInterval(headTimer)
    headTimer = null
  }
}

function clearWaitTimer() {
  if (waitTimer) {
    clearTimeout(waitTimer)
    waitTimer = null
  }
}

function clearPalletTimer(markStopped = false) {
  if (palletTimer) {
    clearInterval(palletTimer)
    palletTimer = null
  }
  if (markStopped && state.palletDetect && state.palletDetect.active) {
    state.palletDetectSeq += 1
    state.palletDetect = {
      ...state.palletDetect,
      version: state.palletDetectSeq,
      updated_ms: Date.now(),
      active: false,
      stage: 'Stopped'
    }
  }
}

function clearMoveTimer() {
  if (moveTimer) {
    clearInterval(moveTimer)
    moveTimer = null
  }
  pathPointsForHigh = []
  state.vel = [0, 0, 0]
  state.wheel_speed = 0
}

/** 停掉点动积分（不改 pose；新 route / stop 时用） */
function stopDriveMotion() {
  clearDriveTimer()
  state.vel = [0, 0, 0]
  state.wheel_speed = 0
}

function startDriveLoopIfNeeded() {
  if (driveTimer) return
  driveTimer = setInterval(() => {
    const vx = state.vel[0] || 0
    const omega = state.vel[2] || 0
    if (Math.abs(vx) < 1e-6 && Math.abs(omega) < 1e-6) {
      clearDriveTimer()
      return
    }
    const dt = DRIVE_TICK_MS / 1000
    const th = state.pose[2] // 度
    const thRad = (th * Math.PI) / 180
    state.pose[0] += vx * Math.cos(thRad) * dt
    state.pose[1] += vx * Math.sin(thRad) * dt
    // vel[2] 仍为 rad/s；pose[2] 为度
    state.pose[2] = th + ((omega * dt) * 180) / Math.PI
  }, DRIVE_TICK_MS)
}

function fmtNow() {
  const d = new Date()
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

function setMockTaskError(code, detail = '', level = 2, ts = '') {
  if (!code) {
    state.taskError = null
    return
  }
  state.taskErrorSeq += 1
  state.taskError = {
    seq: state.taskErrorSeq,
    code: String(code),
    detail: String(detail || ''),
    ts: ts || fmtNow(),
    level: Number(level) || 2
  }
}

function recordRouteTerminal(routeName, termState, modeName = '') {
  if (!routeName || routeName === 'TEMP_DEFAULT') return
  state.lastRouteSeq += 1
  state.lastRouteResult = {
    seq: state.lastRouteSeq,
    routes: routeName,
    state: termState,
    mode: modeName || state.mode || '',
    ts: fmtNow()
  }
}

function routeEnd(termState = 'SUCCESS') {
  const prevName = currentRoutes.routes
  const prevMode = state.mode
  if (prevName && prevName !== 'TEMP_DEFAULT') {
    recordRouteTerminal(prevName, termState, prevMode)
  }
  currentRoutes = { ...DEFAULT_ROUTES }
  state.mode = 'Idle'
  state.substatus = 'Idle'
}

let pendingTaskTimer = null
function clearPendingTaskTimer() {
  if (pendingTaskTimer) {
    clearTimeout(pendingTaskTimer)
    pendingTaskTimer = null
  }
}

function routeBegin(name, cmd) {
  // 真车语义：新 route 启动会 Stop 旧任务（JRoutes.h:54 注释）
  // —— 清理未完成的叉高渐变 / 路径动画 / 点动积分 / head 旋转 / 延迟模拟定时器
  if (forkTimer) {
    clearInterval(forkTimer)
    forkTimer = null
  }
  clearPendingTaskTimer()
  clearMoveTimer()
  clearHeadTimer()
  clearWaitTimer()
  clearPalletTimer(true)
  stopDriveMotion()
  currentRoutes = { routes: name, key: 'a', id: '', status: 'running' }
  state.mode = MODE_NAMES[cmd] || 'Idle'
  state.substatus = MODE_NAMES[cmd] || ''
}

/** head：约 1s 平滑转到目标角（度）；mock_fail 不改角 */
function startHeadSim(name, node) {
  const fail = !!node.mock_fail
  const angleDeg = Number(node.angle || 0)
  routeBegin(name, 'head')
  state.substatus = 'head'
  console.log(`【mock车】head 原地旋转 ${angleDeg}度 fail=${fail}`)

  if (fail) {
    clearPendingTaskTimer()
    pendingTaskTimer = setTimeout(() => {
      pendingTaskTimer = null
      if (node.mock_error_code) setMockTaskError(node.mock_error_code, node.mock_error_detail || '')
      routeEnd('FAIL')
      console.log(`【mock车】head 结束 pose[2]=${state.pose[2].toFixed(3)}deg fail=true`)
    }, HEAD_DURATION_MS)
    return
  }

  const startTh = state.pose[2]
  const delta = angleDeg
  const targetTh = startTh + delta
  const ticks = Math.max(1, Math.round(HEAD_DURATION_MS / HEAD_TICK_MS))
  let step = 0
  clearHeadTimer()
  headTimer = setInterval(() => {
    step += 1
    if (step >= ticks) {
      state.pose[2] = targetTh
      clearHeadTimer()
      routeEnd()
      console.log(`【mock车】head 结束 pose[2]=${state.pose[2].toFixed(3)}deg fail=false`)
      return
    }
    const t = step / ticks
    state.pose[2] = startTh + delta * t
  }, HEAD_TICK_MS)
}

// ---- 仿真路径动画（仅 mock；真车由 Jarvis 自身导航，不走此逻辑）----

function parsePoseXY(poseStr) {
  if (!poseStr) return { x: 0, y: 0 }
  const p = String(poseStr).trim().split(/\s+/).map((v) => parseFloat(v))
  return { x: p[0] || 0, y: p[1] || 0 }
}

function buildPathGraph(data) {
  const pts = {}
  const adj = {}
  const raw = []
  const list = data && data.Objs && Array.isArray(data.Objs.PathPoint) ? data.Objs.PathPoint : []
  for (const pp of list) {
    if (!pp || !pp.name) continue
    raw.push(pp)
    const xy = parsePoseXY(pp.pose)
    pts[pp.name] = xy
    if (!adj[pp.name]) adj[pp.name] = new Set()
  }
  for (const pp of raw) {
    const a = pp.name
    for (const con of pp.connections || []) {
      if (!con || !con.name || !pts[con.name]) continue
      adj[a].add(con.name)
      if (!adj[con.name]) adj[con.name] = new Set()
      adj[con.name].add(a)
    }
  }
  const adjList = {}
  for (const [k, s] of Object.entries(adj)) adjList[k] = [...s]
  return { pts, adj: adjList, raw }
}

function normalizeMapNodeName(name, pts) {
  if (name == null) return null
  const s = String(name).trim()
  if (!s) return null
  const keys = Object.keys(pts)
  const lower = {}
  for (const k of keys) lower[k.toLowerCase()] = k
  const candidates = [s]
  if (s.endsWith('站点') && s.length > 2) candidates.push(s.slice(0, -2))
  else if (s.endsWith('点')) candidates.push(s.slice(0, -1))
  for (const c of candidates) {
    if (pts[c]) return c
    const hit = lower[c.toLowerCase()]
    if (hit) return hit
  }
  return null
}

function bfsShortestPath(adj, start, goal) {
  if (!start || !goal || !adj[start] || !adj[goal]) return null
  if (start === goal) return [start]
  const q = [[start]]
  const seen = new Set([start])
  while (q.length) {
    const path = q.shift()
    const u = path[path.length - 1]
    for (const v of adj[u] || []) {
      if (seen.has(v)) continue
      const next = path.concat(v)
      if (v === goal) return next
      seen.add(v)
      q.push(next)
    }
  }
  return null
}

function findConnection(raw, fromName, toName) {
  const pp = raw.find((p) => p && p.name === fromName)
  if (!pp || !Array.isArray(pp.connections)) return null
  return pp.connections.find((c) => c && c.name === toName) || null
}

function sampleCubic(a, c1, c2, b, n) {
  const out = []
  const steps = Math.max(2, n)
  for (let i = 0; i <= steps; i++) {
    const t = i / steps
    const u = 1 - t
    const x = u * u * u * a.x + 3 * u * u * t * c1.x + 3 * u * t * t * c2.x + t * t * t * b.x
    const y = u * u * u * a.y + 3 * u * u * t * c1.y + 3 * u * t * t * c2.y + t * t * t * b.y
    out.push({ x, y })
  }
  return out
}

function sampleLine(a, b, n) {
  const out = []
  const steps = Math.max(1, n)
  for (let i = 0; i <= steps; i++) {
    const t = i / steps
    out.push({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t })
  }
  return out
}

function edgeSamples(aName, bName, pts, raw) {
  const a = pts[aName]
  const b = pts[bName]
  if (!a || !b) return []
  let con = findConnection(raw, aName, bName)
  let reverse = false
  if (!con) {
    con = findConnection(raw, bName, aName)
    reverse = !!con
  }
  const segLen = Math.hypot(b.x - a.x, b.y - a.y) || 1
  const n = Math.max(8, Math.ceil(segLen / 80))
  let samples
  if (con && Number(con.type) === 1) {
    // 与 CanvasView 一致：控制点相对「连接所在节点」；正向相对 A，反向相对 B 再反转
    if (!reverse) {
      const c1 = { x: a.x + (Number(con.x1) || 0), y: a.y + (Number(con.y1) || 0) }
      const c2 = { x: a.x + (Number(con.x2) || 0), y: a.y + (Number(con.y2) || 0) }
      samples = sampleCubic(a, c1, c2, b, n)
    } else {
      const c1 = { x: b.x + (Number(con.x1) || 0), y: b.y + (Number(con.y1) || 0) }
      const c2 = { x: b.x + (Number(con.x2) || 0), y: b.y + (Number(con.y2) || 0) }
      samples = sampleCubic(b, c1, c2, a, n).reverse()
    }
  } else {
    samples = sampleLine(a, b, n)
  }
  return samples
}

function buildRoutePolyline(nodeNames, pts, raw) {
  if (!nodeNames || nodeNames.length === 0) return []
  if (nodeNames.length === 1) {
    const p = pts[nodeNames[0]]
    return p ? [{ x: p.x, y: p.y }] : []
  }
  const poly = []
  for (let i = 0; i < nodeNames.length - 1; i++) {
    const seg = edgeSamples(nodeNames[i], nodeNames[i + 1], pts, raw)
    if (!seg.length) continue
    if (poly.length) seg.shift() // 去重相邻段接点
    for (const p of seg) poly.push(p)
  }
  return poly
}

function resampleByArcLength(poly, count) {
  if (!poly.length) return []
  if (poly.length === 1 || count <= 1) return [poly[0]]
  const dist = [0]
  for (let i = 1; i < poly.length; i++) {
    dist[i] =
      dist[i - 1] + Math.hypot(poly[i].x - poly[i - 1].x, poly[i].y - poly[i - 1].y)
  }
  const total = dist[dist.length - 1] || 1
  const out = []
  for (let i = 0; i < count; i++) {
    const target = (total * i) / (count - 1)
    let j = 1
    while (j < dist.length && dist[j] < target) j++
    const d0 = dist[j - 1]
    const d1 = dist[j] || d0 + 1
    const t = (target - d0) / (d1 - d0 || 1)
    const a = poly[j - 1]
    const b = poly[j] || a
    out.push({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t })
  }
  return out
}

function fallbackTaskEnd(name, cmd, fail, extraLog, node = null) {
  console.log(
    `【mock车】${cmd} 模拟开始 name=${name} fallback=${extraLog || 'short'} fail=${fail}`
  )
  clearPendingTaskTimer()
  pendingTaskTimer = setTimeout(() => {
    pendingTaskTimer = null
    if (fail && node && node.mock_error_code) {
      setMockTaskError(node.mock_error_code, node.mock_error_detail || '')
    }
    routeEnd(fail ? 'FAIL' : 'SUCCESS')
    console.log(`【mock车】${cmd} 模拟结束 fail=${fail}`)
  }, FALLBACK_TASK_MS)
}

/** follow_back：地图 p1…p5 最短路径约 5s 动画；未知站点回退 2s 无位移（保 week 回归） */
function startFollowBackMove(name, node) {
  const fail = !!node.mock_fail
  routeBegin(name, 'follow_back')
  state.substatus = 'follow_back'

  if (fail) {
    fallbackTaskEnd(name, 'follow_back', true, 'mock_fail', node)
    return
  }

  const graph = buildPathGraph(mapData)
  const start = normalizeMapNodeName(node.start_name, graph.pts)
  const goal = normalizeMapNodeName(node.target_name, graph.pts)
  const hopPath = start && goal ? bfsShortestPath(graph.adj, start, goal) : null

  if (!hopPath || hopPath.length === 0) {
    fallbackTaskEnd(
      name,
      'follow_back',
      false,
      `no_path start=${node.start_name} target=${node.target_name}`
    )
    return
  }

  const rawPoly = buildRoutePolyline(hopPath, graph.pts, graph.raw)
  const ticks = Math.max(2, Math.round(MOVE_DURATION_MS / MOVE_TICK_MS))
  const samples = resampleByArcLength(rawPoly, ticks + 1)
  if (samples.length < 2) {
    fallbackTaskEnd(name, 'follow_back', false, 'empty_poly')
    return
  }

  // 对齐路径起点；yaw 为度，沿切线
  state.pose[0] = samples[0].x
  state.pose[1] = samples[0].y
  const d0x = samples[1].x - samples[0].x
  const d0y = samples[1].y - samples[0].y
  if (d0x !== 0 || d0y !== 0) state.pose[2] = (Math.atan2(d0y, d0x) * 180) / Math.PI

  console.log(
    `【mock车】follow_back 路径动画 name=${name} path=${hopPath.join('→')} duration=${MOVE_DURATION_MS}ms`
  )

  let step = 0
  clearMoveTimer()
  // clearMoveTimer 会清空 pathPoints/vel，需重新写入
  pathPointsForHigh = samples.map((p) => ({ x: p.x, y: p.y }))
  state.vel = [0.3, 0, 0]

  // 每 tick 最多转这么多度，避免弯道硬切（原 0.35rad ≈ 20°）
  const YAW_MAX_STEP = (0.35 * 180) / Math.PI
  const YAW_LERP = 0.35

  function shortestAngleDeltaDeg(from, to) {
    let d = to - from
    while (d > 180) d -= 360
    while (d < -180) d += 360
    return d
  }

  function smoothYawToward(targetDeg) {
    const cur = state.pose[2]
    let delta = shortestAngleDeltaDeg(cur, targetDeg)
    // 指数逼近 + 单步上限
    delta *= YAW_LERP
    if (delta > YAW_MAX_STEP) delta = YAW_MAX_STEP
    if (delta < -YAW_MAX_STEP) delta = -YAW_MAX_STEP
    state.pose[2] = cur + delta
  }

  moveTimer = setInterval(() => {
    step += 1
    if (step >= samples.length) {
      const last = samples[samples.length - 1]
      state.pose[0] = last.x
      state.pose[1] = last.y
      clearMoveTimer()
      routeEnd()
      console.log(
        `【mock车】follow_back 到位 path=${hopPath.join('→')} pose=${state.pose[0].toFixed(1)},${state.pose[1].toFixed(1)}`
      )
      return
    }
    const cur = samples[step]
    const prev = samples[step - 1]
    state.pose[0] = cur.x
    state.pose[1] = cur.y
    const dx = cur.x - prev.x
    const dy = cur.y - prev.y
    if (dx !== 0 || dy !== 0) smoothYawToward((Math.atan2(dy, dx) * 180) / Math.PI)
    pathPointsForHigh = samples.slice(step).map((p) => ({ x: p.x, y: p.y }))
    state.vel = [0.3, 0, 0]
  }, MOVE_TICK_MS)
}

/** 模拟叉高渐变：每 200ms 向目标 pos 步进 10mm。mock_fail:true 时中途停（目标不达）。 */
function startForkSim(name, node) {
  const target = Number(node.pos || 0)
  const fail = !!node.mock_fail
  if (forkTimer) clearInterval(forkTimer)
  routeBegin(name, 'focklift')
  state.substatus = `叉高调整中 ${target}`
  console.log(`【mock车】货叉路线启动 name=${name} 目标=${target}mm fail=${fail}`)
  let steps = 0
  forkTimer = setInterval(() => {
    const diff = target - state.fork_height
    steps += 1
    // mock_fail：走 3 步即中止（模拟任务失败：物理量未达标）
    if (fail && steps >= 3) {
      clearInterval(forkTimer)
      forkTimer = null
      if (node.mock_error_code) setMockTaskError(node.mock_error_code, node.mock_error_detail || '')
      routeEnd('FAIL')
      console.log(`【mock车】货叉失败中止 fork_height=${state.fork_height}（目标 ${target}）`)
      return
    }
    if (Math.abs(diff) <= 10) {
      state.fork_height = target
      clearInterval(forkTimer)
      forkTimer = null
      routeEnd()
      console.log(`【mock车】货叉到位 ${target}mm`)
    } else {
      state.fork_height += Math.sign(diff) * 10
      console.log(`【mock车】叉高 ${state.fork_height}mm → ${target}mm`)
    }
  }, 200)
}

/** 模拟货叉伸缩：每 200ms 向目标步进 10mm。 */
function startForkExtendSim(name, node) {
  const target = Number(node.pos || 0)
  if (forkTimer) clearInterval(forkTimer)
  routeBegin(name, 'forkextend')
  state.substatus = `叉尺调整中 ${target}`
  console.log(`【mock车】货叉伸缩 name=${name} 目标=${target}mm`)
  forkTimer = setInterval(() => {
    const diff = target - state.fork_cur_dis
    if (Math.abs(diff) <= 10) {
      state.fork_cur_dis = target
      clearInterval(forkTimer)
      forkTimer = null
      routeEnd()
      console.log(`【mock车】叉尺到位 ${target}mm`)
    } else {
      state.fork_cur_dis += Math.sign(diff) * 10
    }
  }, 200)
}

/** 离当前位姿最近的 PathPoint 名；地图无点时返回 null。 */
function nearestPathPoint() {
  const graph = buildPathGraph(mapData)
  let best = null
  let bestD = Infinity
  for (const [n, xy] of Object.entries(graph.pts)) {
    if (!xy) continue
    const d = Math.hypot(xy.x - state.pose[0], xy.y - state.pose[1])
    if (d < bestD) {
      bestD = d
      best = n
    }
  }
  return best
}

/** wait：time 秒后结束；-1 一直等待到 stop 或新路线。 */
function startWaitSim(name, node) {
  const sec = Number(node.time)
  routeBegin(name, 'wait')
  state.vel = [0, 0, 0]
  console.log(`【mock车】wait 开始 name=${name} time=${sec}`)
  if (sec >= 0) {
    waitTimer = setTimeout(() => {
      waitTimer = null
      routeEnd()
      console.log(`【mock车】wait 结束 name=${name}`)
    }, sec * 1000)
  }
}

function startGetPalletSim(name, node) {
  const fail = !!node.mock_fail
  routeBegin(name, 'get_pallet')
  state.substatus = 'PalletObserve'
  console.log(`【mock车】get_pallet 模拟开始 name=${name} payload=${JSON.stringify(node)}`)

  const [rx, ry, rth] = state.pose
  const rad = (rth * Math.PI) / 180
  const cos = Math.cos(rad)
  const sin = Math.sin(rad)
  const trueLocalX = -1950
  const trueLocalY = 38
  const trueLocalTh = 2.2
  const toGlobal = (lx, ly, lth) => ({
    x: Number((rx + lx * cos - ly * sin).toFixed(1)),
    y: Number((ry + lx * sin + ly * cos).toFixed(1)),
    th: Number((rth + lth).toFixed(2))
  })
  const palletWidth = 1000
  const palletLength = Number(node.pallet_length) > 0 ? Number(node.pallet_length) : 0
  const needFrames = 5
  const rawSamples = []

  const truePose = toGlobal(trueLocalX, trueLocalY, trueLocalTh)
  const pRad = (truePose.th * Math.PI) / 180
  const pCos = Math.cos(pRad)
  const pSin = Math.sin(pRad)
  const refLine = [
    { x: Number((truePose.x + 2600 * pCos).toFixed(1)), y: Number((truePose.y + 2600 * pSin).toFixed(1)) },
    { x: Number((truePose.x + 1150 * pCos).toFixed(1)), y: Number((truePose.y + 1150 * pSin).toFixed(1)) }
  ]

  state.palletDetectSeq += 1
  state.palletDetect = {
    version: state.palletDetectSeq,
    updated_ms: Date.now(),
    active: true,
    source: 'get_pallet',
    stage: 'PalletObserve',
    frame: 'map',
    source_frame: 'odom',
    filtered: false,
    sample_count: 0,
    need_frames: needFrames,
    pallet_width: palletWidth,
    pallet_length: palletLength,
    raw_samples: []
  }

  let tick = 0
  let maxAbsPoseDiffMs = 0
  const totalTicks = 10
  const tickMs = Math.max(120, Math.round(FALLBACK_TASK_MS / totalTicks))
  clearPalletTimer(false)
  palletTimer = setInterval(() => {
    tick += 1
    const jitterX = (Math.sin(tick * 2.1) * 18)
    const jitterY = (Math.cos(tick * 1.7) * 14)
    const jitterTh = (Math.sin(tick * 1.3) * 0.9)
    const poseDiffMs = Math.round(Math.sin(tick * 1.9) * 12)
    maxAbsPoseDiffMs = Math.max(maxAbsPoseDiffMs, Math.abs(poseDiffMs))
    const timeSync = {
      pose_diff_ms: poseDiffMs,
      max_abs_pose_diff_ms: maxAbsPoseDiffMs,
      cam_age_ms: 62 + (tick % 11),
      sync_reject_count: 0,
      sync_ok: true,
      threshold_ms: 300
    }
    const loc = {
      x: Number((trueLocalX + jitterX).toFixed(1)),
      y: Number((trueLocalY + jitterY).toFixed(1)),
      th: Number((trueLocalTh + jitterTh).toFixed(2))
    }
    const gRaw = toGlobal(loc.x, loc.y, loc.th)
    rawSamples.push(gRaw)
    if (rawSamples.length > 24) rawSamples.shift()

    state.palletDetectSeq += 1
    if (tick < needFrames) {
      state.palletDetect = {
        ...state.palletDetect,
        version: state.palletDetectSeq,
        updated_ms: Date.now(),
        stage: 'PalletObserve',
        sample_count: rawSamples.length,
        raw_pose: gRaw,
        raw_local: loc,
        raw_samples: [...rawSamples],
        time_sync: timeSync
      }
    } else if (tick < totalTicks) {
      const stage = tick < 8 ? 'GotoForward' : 'PalletReach'
      state.substatus = stage
      state.palletDetect = {
        ...state.palletDetect,
        version: state.palletDetectSeq,
        updated_ms: Date.now(),
        stage,
        filtered: true,
        sample_count: rawSamples.length,
        pose: truePose,
        raw_pose: gRaw,
        raw_local: loc,
        raw_samples: [...rawSamples],
        ref_line: refLine,
        time_sync: timeSync
      }
    } else {
      clearPalletTimer(false)
      if (fail && node.mock_error_code) {
        setMockTaskError(node.mock_error_code, node.mock_error_detail || '')
      }
      state.palletDetect = {
        ...state.palletDetect,
        version: state.palletDetectSeq,
        updated_ms: Date.now(),
        active: false,
        stage: fail ? 'Failed' : 'Succeed',
        filtered: !fail || state.palletDetect.filtered,
        pose: state.palletDetect.pose || truePose,
        raw_pose: gRaw,
        raw_local: loc,
        raw_samples: [...rawSamples],
        ref_line: refLine,
        time_sync: timeSync
      }
      routeEnd(fail ? 'FAIL' : 'SUCCESS')
      console.log(`【mock车】get_pallet 模拟结束 fail=${fail}`)
    }
  }, tickMs)
}

/** head/follow_back/get_pallet/charge/auto_drive/wait 节点模拟。mock_fail:true → 无物理效果直接结束。 */
function startTaskSim(name, node) {
  const cmd = node.cmd
  const fail = !!node.mock_fail
  if (cmd === 'follow_back') {
    startFollowBackMove(name, node)
    return
  }
  if (cmd === 'auto_drive') {
    // 车端 start_name 恒为 any；mock 以最近路径点为起点复用 follow_back 的路径动画
    startFollowBackMove(name, { ...node, start_name: nearestPathPoint(), target_name: node.goal_name })
    state.mode = MODE_NAMES.auto_drive
    state.substatus = `前往${node.goal_name}`
    return
  }
  if (cmd === 'wait') {
    startWaitSim(name, node)
    return
  }
  if (cmd === 'head') {
    startHeadSim(name, node)
    return
  }
  if (cmd === 'get_pallet') {
    startGetPalletSim(name, node)
    return
  }
  routeBegin(name, cmd)
  state.substatus = cmd
  console.log(`【mock车】${cmd} 模拟开始 name=${name} payload=${JSON.stringify(node)}`)
  clearPendingTaskTimer()
  pendingTaskTimer = setTimeout(() => {
    pendingTaskTimer = null
    if (cmd === 'charge' && !fail) state.charing = true
    if (cmd === 'reset_task' && !fail) {
      state.taskError = null
      if (node.needforkreset) {
        state.fork_height = state.fork_down || 75
        state.fork_cur_dis = 0
      }
    }
    if (fail && node.mock_error_code) {
      setMockTaskError(node.mock_error_code, node.mock_error_detail || '')
    }
    routeEnd(fail ? 'FAIL' : 'SUCCESS')
    if (cmd === 'charge' && !fail) state.substatus = '充电中'
    console.log(`【mock车】${cmd} 模拟结束 fail=${fail}`)
  }, FALLBACK_TASK_MS)
}

function formatDriverHex(code) {
  const n = Math.max(0, Math.floor(Number(code) || 0))
  return '0x' + n.toString(16).toUpperCase().padStart(4, '0')
}

function activeFaultsPayload() {
  const list = [...state.activeFaults]
  if (!state.omitDriverStatus && state.driverStatus && Number(state.driverStatus.system_error_code) > 0) {
    list.push({
      code: formatDriverHex(state.driverStatus.system_error_code),
      source: 'driver',
      level: 2,
      detail: String(state.driverStatus.system_status || ''),
      ts: ''
    })
  }
  return list
}

const PHASE_CODES = {
  WAITING_SENSORS: 0,
  LOADING_MAP: 1,
  WAITING_MAP: 2,
  WAITING_INITIAL_POSE: 3,
  INITIALIZING: 4,
  TRACKING: 5,
  ERROR: 100
}

const loc3d = {
  available: true,
  phase: 5,
  phase_name: 'TRACKING',
  scan_seen: true,
  odom_available: true,
  map_loading: false,
  map_ready: true,
  initialized: true,
  health_available: true,
  map_epoch: 1,
  active_map_name: '',
  active_map_path: '',
  last_map_error: '',
  detail: 'localization health is available',
  updated_at_ms: Date.now(),
  switch_active: false,
  switch_state: 'idle',
  switch_id: '',
  target_map_entry: '',
  target_map_name: '',
  target_map_path: '',
  old_epoch: 0,
  index_saved: true,
  switch_error: '',
  switch_message: '',
  timer: null,
  seq: 0
}

const loc3dDebug = {
  delayMs: 250,
  rejectMessage: '',
  failError: '',
  enterError: '',
  timeoutError: '',
  indexSaveFailed: false,
  mapIndexInvalidResponse: false
}

// ---- 自动标定模拟（对齐 jarvis-fork JAutoCalibration + JModeForkCalibration） ----
const VALID_CAL_STEPS = new Set([
  'CalWheelZero',
  'CalWheelRadius',
  'CalWheelBase',
  'CalWheelBaseHigh',
  'CalWheelOffsetY',
  'CalWheelLimit',
  'CalResetLocation',
  'CalLaserYaw',
  'CalLaserX',
  'CalLidar3dYaw',
  'CalLidar3dSe2',
  'CalFork'
])

const mockCal = {
  running: false,
  phase: 'idle',
  state: 'CalInit',
  active_step: '',
  sub_phase: '',
  progress_pct: 0,
  countdown_sec: 0,
  retry_count: 0,
  retry_max: 0,
  dry_run: false,
  pending_lidar3d_apply: false,
  pending_lidar3d_kind: '',
  fail_code: '',
  fail_reason: '',
  timer: null,
  tick: 0,
  totalTicks: 10,
  lidar3dExt: {
    x_m: 1.472,
    y_m: 0.0,
    yaw_deg: 0.0,
    delta_x_m: 0.0,
    delta_y_m: 0.0,
    delta_yaw_deg: 0.0
  },
  pendingLidar3d: { dx: 0, dy: 0, dyaw: 0, bias: 0 },
  metrics: {
    front_offset_deg: 0,
    back_offset_deg: 0,
    loc_dis_mm: 0,
    odom_dis_mm: 0,
    run_index: 0,
    run_total: 0,
    direction: '',
    fork_extend_times: 0,
    fork_retract_times: 0,
    fork_total: 10,
    fork_max_zero_pos: 10897223,
    fork_max_extend_pos: 644,
    lidar3d: {}
  },
  debug: {
    stepMs: 900,
    laser2dNodeReady: true,
    lidar3dPoseReady: true,
    failStep: '',
    failCode: 'calibration_failed',
    failReason: 'mock injected failure'
  }
}

function calibrationPayload() {
  const autoCalEnable = !!(paramValues.calibration && paramValues.calibration.auto_cal_enable)
  return {
    available: true,
    running: mockCal.running,
    phase: mockCal.phase,
    state: mockCal.state,
    active_step: mockCal.active_step,
    sub_phase: mockCal.sub_phase,
    progress_pct: mockCal.progress_pct,
    countdown_sec: mockCal.countdown_sec,
    retry_count: mockCal.retry_count,
    retry_max: mockCal.retry_max,
    dry_run: mockCal.dry_run,
    pending_lidar3d_apply: mockCal.pending_lidar3d_apply,
    pending_lidar3d_kind: mockCal.pending_lidar3d_kind,
    fail_code: mockCal.fail_code,
    fail_reason: mockCal.fail_reason,
    metrics: {
      ...mockCal.metrics,
      lidar3d: {
        ...(mockCal.metrics.lidar3d || {}),
        cur_x_m: mockCal.lidar3dExt.x_m,
        cur_y_m: mockCal.lidar3dExt.y_m,
        cur_yaw_deg: mockCal.lidar3dExt.yaw_deg,
        cur_delta_x_m: mockCal.lidar3dExt.delta_x_m,
        cur_delta_y_m: mockCal.lidar3dExt.delta_y_m,
        cur_delta_yaw_deg: mockCal.lidar3dExt.delta_yaw_deg
      }
    },
    readiness: {
      laser2d_node_ready: !!mockCal.debug.laser2dNodeReady,
      lidar3d_pose_ready: !!mockCal.debug.lidar3dPoseReady,
      lidar3d_pose_age_ms: mockCal.debug.lidar3dPoseReady ? 45 : -1,
      auto_cal_enable: autoCalEnable,
      fork_cal_available: true
    }
  }
}

function stopMockCalibration(reason = 'stopped_by_user') {
  if (mockCal.timer) {
    clearInterval(mockCal.timer)
    mockCal.timer = null
  }
  const wasRunning = mockCal.running
  mockCal.running = false
  mockCal.state = 'CalInit'
  mockCal.countdown_sec = 0
  if (wasRunning) {
    mockCal.phase = 'stopped'
    mockCal.sub_phase = 'stopped'
    mockCal.fail_code = 'stopped'
    mockCal.fail_reason = reason || 'stopped_by_user'
    state.mode = 'Stop'
    state.substatus = '已停止'
    state.vel = [0, 0, 0]
    state.steer_angle = 0
    state.wheel_speed = 0
  }
}

function finishMockCalibrationStep(step) {
  if (mockCal.timer) {
    clearInterval(mockCal.timer)
    mockCal.timer = null
  }
  if (mockCal.debug.failStep && mockCal.debug.failStep === step) {
    mockCal.running = false
    mockCal.phase = 'failed'
    mockCal.state = 'CalFailed'
    mockCal.sub_phase = 'failed'
    mockCal.fail_code = mockCal.debug.failCode || 'calibration_failed'
    mockCal.fail_reason = mockCal.debug.failReason || 'mock injected failure'
    state.mode = 'Stop'
    state.vel = [0, 0, 0]
    state.steer_angle = 0
    return
  }

  // 写入各步骤标定结果（对齐真车参数段与单位）
  const cal = paramValues.calibration
  const rob = paramValues.robot
  const las = paramValues.laser
  if (step === 'CalWheelZero') {
    cal['0_Front'] = Number(((Number(cal['0_Front']) || 4.1) + 0.18).toFixed(2))
    cal['0_Back'] = Number(((Number(cal['0_Back']) || 4.2) - 0.12).toFixed(2))
    mockCal.metrics.front_offset_deg = 0.04
    mockCal.metrics.back_offset_deg = 0.03
  } else if (step === 'CalWheelRadius') {
    cal.wheel_radius = Math.round((Number(cal.wheel_radius) || 2300) + 14)
    mockCal.metrics.loc_dis_mm = 1003.4
    mockCal.metrics.odom_dis_mm = 998.1
  } else if (step === 'CalWheelBase') {
    const nextK = Math.round((Number(cal.wheel_base_K) || 1190) + 6)
    cal.wheel_base_K = nextK
    rob.size_zhoujk = nextK
    if (String(rob.robot_sub_type || 'R1500') !== 'P1500') {
      cal.wheel_base_M = nextK
      rob.size_zhoujm = nextK
    }
  } else if (step === 'CalWheelBaseHigh') {
    const nextM = Math.round((Number(cal.wheel_base_M) || 1190) + 10)
    cal.wheel_base_M = nextM
    rob.size_zhoujm = nextM
    state.fork_height = 75
  } else if (step === 'CalWheelLimit') {
    cal.AntiClockwise_limit90_left = Number(((Number(cal.AntiClockwise_limit90_left) || 0.15) + 0.34).toFixed(2))
    cal.Clockwise_limit90_right = Number(((Number(cal.Clockwise_limit90_right) || -0.1) - 0.28).toFixed(2))
  } else if (step === 'CalLaserYaw') {
    las.pos_th = Number(((Number(las.pos_th) || 0) + 0.42).toFixed(2))
  } else if (step === 'CalLaserX') {
    las.pos_x = Math.round((Number(las.pos_x) || 1372) + 14)
  } else if (step === 'CalLidar3dYaw') {
    const oldYaw = Number(mockCal.lidar3dExt.delta_yaw_deg) || 0
    const bias = 1.52
    const newYaw = Number((oldYaw + bias).toFixed(4))
    const applied = !mockCal.dry_run
    if (applied) mockCal.lidar3dExt.delta_yaw_deg = newYaw
    mockCal.pending_lidar3d_apply = !applied
    mockCal.pending_lidar3d_kind = applied ? '' : 'yaw'
    mockCal.pendingLidar3d = { dx: mockCal.lidar3dExt.delta_x_m, dy: mockCal.lidar3dExt.delta_y_m, dyaw: newYaw, bias }
    mockCal.metrics.lidar3d = {
      kind: 'yaw',
      ok: true,
      applied,
      measured_bias_deg: bias,
      yaw_std_deg: 0.11,
      dir_diff_deg: 0.16,
      valid_runs: 4,
      used_runs: 4,
      total_runs: 4,
      old_delta_yaw_deg: oldYaw,
      new_delta_yaw_deg: newYaw,
      reject_reason: ''
    }
  } else if (step === 'CalLidar3dSe2') {
    const newDx = Number(((Number(mockCal.lidar3dExt.delta_x_m) || 0) + 0.014).toFixed(4))
    const newDy = Number(((Number(mockCal.lidar3dExt.delta_y_m) || 0) - 0.008).toFixed(4))
    const bias = 1.54
    const newDyaw = Number(((Number(mockCal.lidar3dExt.delta_yaw_deg) || 0) + bias).toFixed(4))
    const applied = !mockCal.dry_run
    if (applied) {
      mockCal.lidar3dExt.delta_x_m = newDx
      mockCal.lidar3dExt.delta_y_m = newDy
      mockCal.lidar3dExt.delta_yaw_deg = newDyaw
    }
    mockCal.pending_lidar3d_apply = !applied
    mockCal.pending_lidar3d_kind = applied ? '' : 'se2'
    mockCal.pendingLidar3d = { dx: newDx, dy: newDy, dyaw: newDyaw, bias }
    mockCal.metrics.lidar3d = {
      kind: 'se2',
      ok: true,
      applied,
      measured_bias_deg: bias,
      yaw_std_deg: 0.12,
      dir_diff_deg: 0.18,
      valid_runs: 4,
      used_runs: 4,
      trans_change_x_m: 0.014,
      trans_change_y_m: -0.008,
      rot_rms_m: 0.009,
      rot_dir_diff_m: 0.016,
      new_delta_x_m: newDx,
      new_delta_y_m: newDy,
      new_delta_yaw_deg: newDyaw,
      reject_reason: ''
    }
  } else if (step === 'CalFork') {
    rob.Zero_encoder = Math.round((Number(rob.Zero_encoder) || 10897223) + 17)
    rob.Max_ForkDis = Math.round((Number(rob.Max_ForkDis) || 644) + 4)
    mockCal.metrics.fork_extend_times = 10
    mockCal.metrics.fork_retract_times = 10
    mockCal.metrics.fork_max_zero_pos = rob.Zero_encoder
    mockCal.metrics.fork_max_extend_pos = rob.Max_ForkDis
    state.fork_cur_dis = 0
  }

  mockCal.running = false
  mockCal.phase = 'succeeded'
  mockCal.state = 'CalSucceed'
  mockCal.sub_phase = 'done'
  mockCal.progress_pct = 100
  mockCal.countdown_sec = 0
  state.mode = 'Stop'
  state.substatus = '待命'
  state.vel = [0, 0, 0]
  state.steer_angle = 0
  state.wheel_speed = 0
}

function startMockCalibration(packet) {
  if (mockCal.running) return { succeed: false, error: 'calibration_already_running' }
  if (loc3d.switch_active || loc3d.map_loading) return { succeed: false, error: 'loc3d_map_loading' }
  if (!state.motor || alarmOf() === 'estop') return { succeed: false, error: 'estop_or_motor_disabled' }
  if (state.charing) return { succeed: false, error: 'vehicle_charging' }
  if (!state.auto_mode) return { succeed: false, error: 'manual_mode' }
  if (isMoving()) return { succeed: false, error: 'robot_moving' }

  const step = String(packet?.step || '').trim()
  if (!VALID_CAL_STEPS.has(step)) return { succeed: false, error: 'invalid_calibration_step' }
  const opts = packet && typeof packet.options === 'object' ? packet.options : packet || {}
  const subType = String(paramValues.robot?.robot_sub_type || 'R1500')
  if (step === 'CalWheelBaseHigh' && subType !== 'P1500') {
    return { succeed: false, error: 'step_only_for_p1500' }
  }
  if (typeof opts.auto_cal_enable === 'boolean') {
    paramValues.calibration.auto_cal_enable = opts.auto_cal_enable
  }
  let writeConfig = true
  if (typeof opts.write_config === 'boolean') writeConfig = opts.write_config
  if (typeof opts.dry_run === 'boolean') writeConfig = !opts.dry_run

  mockCal.running = true
  mockCal.phase = 'running'
  mockCal.state = step
  mockCal.active_step = step
  mockCal.sub_phase = 'starting'
  mockCal.progress_pct = 0
  mockCal.countdown_sec = 0
  mockCal.retry_count = 0
  mockCal.retry_max = step === 'CalWheelZero' ? 5 : step === 'CalLaserYaw' || step === 'CalLaserX' ? 3 : 0
  mockCal.dry_run = !writeConfig
  mockCal.fail_code = ''
  mockCal.fail_reason = ''
  mockCal.tick = 0
  mockCal.totalTicks = 8
  if (step === 'CalFork') {
    mockCal.metrics.fork_extend_times = 0
    mockCal.metrics.fork_retract_times = 0
  }
  // 任何新步骤启动均清空陈旧 3D 质检卡与待应用标记
  mockCal.pending_lidar3d_apply = false
  mockCal.pending_lidar3d_kind = ''
  mockCal.metrics.lidar3d = {}

  state.mode = step === 'CalFork' ? 'ModeForkCalibration' : 'ModeAutoCalibration'
  state.substatus = '标定中'

  const tickMs = Math.max(40, Math.round((mockCal.debug.stepMs || 900) / mockCal.totalTicks))
  mockCal.timer = setInterval(() => {
    if (!mockCal.running) return
    if (!state.motor || alarmOf() === 'estop') {
      stopMockCalibration('estop_or_motor_disabled')
      return
    }
    if (state.charing) {
      stopMockCalibration('vehicle_charging')
      return
    }
    if (!state.auto_mode) {
      stopMockCalibration('manual_mode')
      return
    }
    mockCal.tick += 1
    const f = Math.min(1, mockCal.tick / mockCal.totalTicks)
    mockCal.progress_pct = Math.min(99, Math.round(f * 100))

    if (step === 'CalWheelLimit') {
      if (f < 0.3) {
        mockCal.sub_phase = 'rotate_left'
        mockCal.countdown_sec = 0
        state.steer_angle = 90
      } else if (f < 0.72) {
        mockCal.sub_phase = 'wait_60s'
        mockCal.countdown_sec = Math.max(1, Math.ceil(((0.72 - f) / 0.42) * 60))
        state.steer_angle = 0
      } else {
        mockCal.sub_phase = 'rotate_right'
        mockCal.countdown_sec = 0
        state.steer_angle = -90
      }
    } else if (step === 'CalLidar3dSe2') {
      if (f < 0.58) {
        mockCal.sub_phase = 'se2_straight_settle'
        mockCal.metrics.run_index = Math.min(4, Math.max(1, Math.ceil((f / 0.58) * 4)))
        mockCal.metrics.run_total = 4
        mockCal.metrics.direction = mockCal.metrics.run_index % 2 === 1 ? 'FWD' : 'BACK'
        state.vel = [mockCal.metrics.direction === 'FWD' ? 300 : -300, 0, 0]
        state.steer_angle = 0
      } else {
        mockCal.sub_phase = 'se2_rotation'
        mockCal.metrics.run_index = f < 0.79 ? 1 : 2
        mockCal.metrics.run_total = 2
        mockCal.metrics.direction = mockCal.metrics.run_index === 1 ? 'CCW' : 'CW'
        state.vel = [0, 0, mockCal.metrics.run_index === 1 ? 0.17 : -0.17]
        state.steer_angle = 90
      }
    } else if (step === 'CalLidar3dYaw') {
      mockCal.sub_phase = 'static_start_settle'
      mockCal.metrics.run_index = Math.min(4, Math.max(1, Math.ceil(f * 4)))
      mockCal.metrics.run_total = 4
      mockCal.metrics.direction = mockCal.metrics.run_index % 2 === 1 ? 'FWD' : 'BACK'
      state.vel = [mockCal.metrics.direction === 'FWD' ? 300 : -300, 0, 0]
    } else if (step === 'CalFork') {
      const cyc = Math.min(10, Math.max(1, Math.ceil(f * 10)))
      const ext = mockCal.tick % 2 === 1
      mockCal.sub_phase = ext ? 'fork_extending' : 'fork_retracting'
      mockCal.metrics.fork_extend_times = ext ? cyc : Math.max(0, cyc - 1)
      mockCal.metrics.fork_retract_times = ext ? Math.max(0, cyc - 1) : cyc
      state.fork_cur_dis = ext ? 620 : 10
    } else if (step === 'CalWheelBase' || step === 'CalWheelBaseHigh') {
      mockCal.sub_phase = 'rotating_1800'
      state.steer_angle = 90
      if (step === 'CalWheelBaseHigh') state.fork_height = f > 0.85 ? 75 : 210
    } else {
      mockCal.sub_phase = 'running'
      state.vel = [100, 0, 0]
    }

    if (mockCal.tick >= mockCal.totalTicks) {
      finishMockCalibrationStep(step)
    }
  }, tickMs)

  return { succeed: true, status: calibrationPayload() }
}

function writeStrictMapIndex(entry, loadedName) {
  if (loc3dDebug.indexSaveFailed) return false
  try {
    const cfgPath = path.join(MAP_DIR, 'map.json')
    let payload
    if (entry.isPackage) {
      const assetId = loadedName.split('/')[0]
      const compatName = `${COMPAT_3D_MAP_PREFIX}${assetId}.json`
      const compatPath = path.join(MAP_DIR, compatName)
      const tmpCompat = path.join(MAP_DIR, `.mock_compat_${process.pid}_${Date.now()}.tmp`)
      try {
        fs.linkSync(entry.map2dPath, tmpCompat)
      } catch {
        fs.copyFileSync(entry.map2dPath, tmpCompat)
      }
      fs.renameSync(tmpCompat, compatPath)
      payload = { name: compatName, project: loadedName }
    } else {
      payload = { name: loadedName }
    }
    const tmpPath = path.join(MAP_DIR, `.mock_map_tmp_${process.pid}_${Date.now()}.json`)
    fs.writeFileSync(tmpPath, JSON.stringify(payload, null, 2) + '\n', 'utf8')
    fs.renameSync(tmpPath, cfgPath)
    return true
  } catch {
    return false
  }
}

function syncLoc3dBaselineFromCurrentMap() {
  const cur = resolveMapEntry(state.map_name)
  if (cur.ok && cur.is3dPackage) {
    loc3d.active_map_name = cur.projectName
    loc3d.active_map_path = cur.projectPath
    loc3d.map_ready = true
  }
}

function loc3dPayload() {
  const is3d = state.localization_mode === '3d'
  return {
    available: is3d ? !!loc3d.available : false,
    phase: loc3d.phase,
    phase_name: loc3d.phase_name,
    scan_seen: !!loc3d.scan_seen,
    odom_available: !!loc3d.odom_available,
    map_loading: !!loc3d.map_loading,
    map_ready: !!loc3d.map_ready,
    initialized: !!loc3d.initialized,
    health_available: !!loc3d.health_available,
    map_epoch: loc3d.map_epoch,
    active_map_name: loc3d.active_map_name,
    active_map_path: loc3d.active_map_path,
    last_map_error: loc3d.last_map_error,
    detail: loc3d.detail,
    updated_at_ms: loc3d.updated_at_ms,
    switch_state: loc3d.switch_state,
    switch_id: loc3d.switch_id,
    target_map_entry: loc3d.target_map_entry,
    target_map_name: loc3d.target_map_name,
    target_map_path: loc3d.target_map_path,
    old_epoch: loc3d.old_epoch,
    index_saved: !!loc3d.index_saved,
    switch_error: loc3d.switch_error,
    switch_message: loc3d.switch_message
  }
}

function lowPayload() {
  return {
    type: 'low',
    name: state.name,
    ip: state.ip,
    robot_type: state.robot_type,
    mode: state.mode,
    status: `${state.mode},${state.substatus}`, // 真车: status="mode,status"（JWebService.cpp:154）
    map_name: state.map_name,
    localization_mode: state.localization_mode,
    ...(state.omitLocalizationState ? {} : { localization_state: loc3dPayload() }),
    calibration: calibrationPayload(),
    score: state.score,
    battery: state.battery,
    charing: state.charing,
    ctrl_mode: state.ctrl_mode,
    safe: state.safe,
    motor: state.motor,
    alarm: alarmOf(),
    ...(state.omitTruckState ? {} : { truck_state: state.truck_state }),
    ...(state.omitDriverStatus ? {} : { driver_status: { ...state.driverStatus } }),
    ...(state.omitFaults
      ? {}
      : {
          faults: {
            active: activeFaultsPayload(),
            task_error: state.taskError,
            last_route_result: state.lastRouteResult
          }
        }),
    // 注意：真车 /api/state 无 speed 字段
    current_routes: currentRoutes,
    fork_info: forkInfo(),
    input: Array.isArray(state.input) ? [...state.input] : [],
    output: [],
    virtual: []
  }
}

function laserPoints(pts) {
  return pts.map(([px, py]) => `${Math.round(px)} ${Math.round(py)}`).join(' ') + ' '
}

let cachedObsPoints = []
let cachedObsMd5 = ''

function flatObsPoints() {
  if (!mapData || !Array.isArray(mapData.ObsPoints)) return []
  if (cachedObsMd5 === activeMapMd5 && cachedObsPoints.length > 0) return cachedObsPoints
  const pts = []
  for (const row of mapData.ObsPoints) {
    if (!Array.isArray(row) || row.length < 2) continue
    const ox = Number(row[0])
    if (!Number.isFinite(ox)) continue
    for (let i = 1; i < row.length; i++) {
      const oy = Number(row[i])
      if (Number.isFinite(oy)) pts.push([ox, oy])
    }
  }
  cachedObsPoints = pts
  cachedObsMd5 = activeMapMd5
  return pts
}

let cachedMainLaserKey = ''
let cachedMainLaserPts = []

function simulatedMainLaserGlobal() {
  const obs = flatObsPoints()
  const [rx, ry, rthDeg] = state.pose
  if (obs.length < 20) {
    return [
      [rx + 800, ry + 200],
      [rx + 900, ry],
      [rx + 800, ry - 200]
    ]
  }
  const src = Array.isArray(state.true_pose) && state.true_pose.length >= 3 ? state.true_pose : state.pose
  const key = `${activeMapMd5}|${rx},${ry},${rthDeg}|${src[0]},${src[1]},${src[2]}`
  if (key === cachedMainLaserKey && cachedMainLaserPts.length > 0) {
    return cachedMainLaserPts
  }
  const [tx, ty, tthDeg] = src
  const trad = (tthDeg * Math.PI) / 180
  const tc = Math.cos(trad)
  const ts = Math.sin(trad)
  const BINS = 180
  const bestR2 = new Float64Array(BINS).fill(Infinity)
  const bestLx = new Float64Array(BINS)
  const bestLy = new Float64Array(BINS)
  const maxR2 = 15000 * 15000
  const minR2 = 250 * 250

  for (let i = 0; i < obs.length; i++) {
    const dx = obs[i][0] - tx
    const dy = obs[i][1] - ty
    const r2 = dx * dx + dy * dy
    if (r2 < minR2 || r2 > maxR2) continue
    const lx = dx * tc + dy * ts
    const ly = -dx * ts + dy * tc
    const ang = Math.atan2(ly, lx)
    const b = Math.min(BINS - 1, Math.max(0, Math.floor(((ang + Math.PI) / (2 * Math.PI)) * BINS)))
    if (r2 < bestR2[b]) {
      bestR2[b] = r2
      bestLx[b] = lx
      bestLy[b] = ly
    }
  }

  const rrad = (rthDeg * Math.PI) / 180
  const rc = Math.cos(rrad)
  const rs = Math.sin(rrad)
  const out = []
  for (let b = 0; b < BINS; b++) {
    if (!Number.isFinite(bestR2[b])) continue
    const lx = bestLx[b]
    const ly = bestLy[b]
    out.push([rx + lx * rc - ly * rs, ry + lx * rs + ly * rc])
  }
  const result =
    out.length < 12
      ? [
          [rx + 800, ry + 200],
          [rx + 900, ry],
          [rx + 800, ry - 200]
        ]
      : out
  cachedMainLaserKey = key
  cachedMainLaserPts = result
  return result
}

function laserData() {
  const [x, y] = state.pose
  const groups = [
    {
      name: 'laser',
      pts: simulatedMainLaserGlobal()
    },
    {
      name: 'laser_back',
      pts: [
        [x - 700, y + 150],
        [x - 800, y],
        [x - 700, y - 150]
      ]
    },
    {
      name: 'sonar',
      pts: [
        [x + 400, y + 350],
        [x + 400, y - 350]
      ]
    }
  ]
  const data = groups.map((g) => ({
    name: g.name,
    num: g.pts.length,
    points: laserPoints(g.pts)
  }))
  return { size: data.length, data }
}

function highPayload() {
  const payload = {
    type: 'high',
    vel: state.vel.join(','),
    pose: state.pose.join(','),
    laser_data: laserData(),
    path_points: { points: pathPointsForHigh },
    clearances: { points: [] },
    // 与 CanvasView 一致：毫米口径（非米）
    robot_size: { width: 900, length: 2200, length_front: 1200, length_rear: 1000 }
  }
  if (!state.omitSteer) {
    payload.steer_angle = Number(state.steer_angle.toFixed(2))
    payload.wheel_speed = Number(state.wheel_speed.toFixed(1))
  }
  if (!state.omitPalletDetect && state.palletDetect) {
    payload.pallet_detect = state.palletDetect
  }
  return payload
}

// GET /api/state 返回合并视图（executor 查询与前端 loadInitial 都用它）
function statePayload() {
  const payload = {
    ...lowPayload(),
    pose: state.pose.join(','),
    vel: state.vel.join(','),
    laser_data: laserData()
  }
  if (!state.omitSteer) {
    payload.steer_angle = Number(state.steer_angle.toFixed(2))
    payload.wheel_speed = Number(state.wheel_speed.toFixed(1))
  }
  if (!state.omitPalletDetect && state.palletDetect) {
    payload.pallet_detect = state.palletDetect
  }
  return payload
}

// ---- control 指令处理（真车控制端点统一响应 {"succeed":true}）----
function handleControl(action, payload) {
  const p = payload || {}
  console.log(`【mock车】收到指令 action=${action} payload=${JSON.stringify(p)}`)
  switch (action) {
    case 'drive': {
      if (!state.motor) break
      // 真车：trans=mm/s，rot=转向幅度，speed 恒定；mode 保持 Idle
      const trans = Number(p.trans || 0)
      const rot = Number(p.rot || 0)
      state.speed = Number(p.speed || state.speed)
      state.substatus = trans > 0 ? '前进' : trans < 0 ? '后退' : rot !== 0 ? '转向' : '点动'
      const vx = trans // mm/s
      const omega = (rot / 50) * DRIVE_ANG_AT_ROT50 // rad/s
      state.vel = [vx, 0, omega]
      state.wheel_speed = vx
      state.steer_angle = Math.max(-90, Math.min(90, (rot / 50) * 45))
      if (Math.abs(vx) < 1e-6 && Math.abs(omega) < 1e-6) {
        clearDriveTimer()
      } else {
        startDriveLoopIfNeeded()
      }
      break
    }
    case 'stop':
      stopMockCalibration('stop_command')
      if (forkTimer) {
        clearInterval(forkTimer)
        forkTimer = null
      }
      clearPendingTaskTimer()
      clearMoveTimer()
      clearHeadTimer()
      clearWaitTimer()
      clearPalletTimer(true)
      stopDriveMotion()
      routeEnd('INTERRUPT')
      state.vel = [0, 0, 0]
      state.charing = false
      break
    case 'motor':
      state.motor = !(p.flag === false || p.flag === 0)
      if (!state.motor) {
        state.alarm = 'estop'
        stopMockCalibration('estop_or_motor_disabled')
      } else {
        if (state.alarm === 'estop') state.alarm = 'normal'
        if (state.truck_state === 'estop') state.truck_state = 'none'
      }
      break
    case 'safe':
      state.safe = !(p.flag === false || p.flag === 0)
      break
    case 'idle':
      clearHeadTimer()
      stopDriveMotion()
      state.mode = 'Idle'
      state.substatus = '待机'
      state.vel = [0, 0, 0]
      state.charing = false
      break
    case 'dock':
      // 真车 dock：车端自己找最近 Dock 点发 charge/steer_charge → ModeCharge
      state.mode = 'ModeCharge'
      state.substatus = '回充中'
      state.vel = [0, 0, 0]
      break
    case 'goto':
      state.mode = 'ModeGoto'
      state.substatus = `前往${p.goal || p.target || '目标点'}`
      break
    case 'autodrive': {
      const goalName = String(p.goal_name || '').trim()
      const graph = buildPathGraph(mapData)
      const matched = normalizeMapNodeName(goalName, graph.pts)
      if (!goalName || !matched) {
        return { succeed: false, error: 'point_not_found', message: `未找到点位: ${goalName}` }
      }
      startFollowBackMove('ActiveMode', {
        cmd: 'auto_drive',
        start_name: nearestPathPoint(),
        target_name: matched,
        goal_name: matched
      })
      state.mode = MODE_NAMES.auto_drive
      state.substatus = `auto_drive to ${matched}`
      break
    }
    case 'scheduler':
    case 'routes': {
      // 内联路线（真车结构）：{name, content:{a:{cmd,...}}}；命名路线 {routes,key,id}
      const content = p.content && typeof p.content === 'object' ? p.content : {}
      const nodes = Object.values(content).filter((v) => v && typeof v === 'object' && v.cmd)
      const name = String(p.name || p.routes || action)
      const forkNode = nodes.find((n) => n.cmd === 'focklift')
      const extendNode = nodes.find((n) => n.cmd === 'forkextend')
      const taskNode = nodes.find((n) =>
        ['head', 'follow_back', 'get_pallet', 'charge', 'auto_drive', 'wait', 'reset_task'].includes(n.cmd)
      )
      if (forkNode) {
        startForkSim(name, forkNode)
      } else if (extendNode) {
        startForkExtendSim(name, extendNode)
      } else if (taskNode) {
        startTaskSim(name, taskNode)
      } else {
        console.log(`【mock车】未模拟的route节点 payload=${JSON.stringify(p)}`)
      }
      break
    }
    case 'schedulerthis':
      console.log('【mock车】警告：schedulerthis 已废弃（真车 404），请用 /api/control/scheduler')
      break
    case 'map': {
      const target = String(p.name || '').trim()
      const reload3d = !!p.reload_3d
      if (loc3d.switch_active) {
        return {
          succeed: false,
          error: 'loc3d_switch_in_progress',
          message: '已有 3D 地图切换任务正在进行，请等待当前切换完成',
          map_name: state.map_name,
          switch_id: loc3d.switch_id,
          target_map_name: loc3d.target_map_entry
        }
      }
      if (isMoving()) {
        return { succeed: false, error: 'robot_moving', message: '车辆运动中，禁止切换或重载地图', map_name: state.map_name }
      }
      if (currentRoutes.routes && currentRoutes.routes !== 'TEMP_DEFAULT') {
        return { succeed: false, error: 'route_busy', message: '车端路线执行中，禁止切换或重载地图', map_name: state.map_name }
      }
      const entry = resolveMapEntry(target)
      if (!entry.ok) {
        return { succeed: false, error: entry.error, message: entry.message, map_name: state.map_name }
      }
      const locMode = state.localization_mode || '2d'
      if (locMode === '2d' && entry.is3dPackage) {
        return { succeed: false, error: 'map_mode_mismatch', message: '当前为 2D 定位模式，禁止切换到 3D 地图包', map_name: state.map_name }
      }
      if (locMode === '3d' && !entry.is3dPackage) {
        return { succeed: false, error: 'map_mode_mismatch', message: '当前为 3D 定位模式，禁止切换到 2D 地图', map_name: state.map_name }
      }
      const prevName = state.map_name

      // 3D 模式：同图且活动地图一致时仅同步重载 2D 路网；跨图或强制 reload_3d 时走 Traverse 异步 LoadMap 流程
      if (locMode === '3d') {
        if (!loc3d.active_map_path && prevName) syncLoc3dBaselineFromCurrentMap()
        const same2dOnly =
          !reload3d &&
          prevName === target &&
          loc3d.available &&
          loc3d.phase_name !== 'ERROR' &&
          !loc3d.map_loading &&
          loc3d.map_ready &&
          loc3d.active_map_path === entry.projectPath &&
          loc3d.active_map_name === entry.projectName

        if (!same2dOnly) {
          if (!loc3d.available) {
            return {
              succeed: false,
              error: 'loc3d_service_unavailable',
              message: '3D 定位服务不可达，未修改当前地图',
              map_name: state.map_name
            }
          }
          if (loc3d.phase_name === 'ERROR') {
            return {
              succeed: false,
              error: 'loc3d_node_error',
              message: `3D 定位节点处于 ERROR 状态，停止切图${loc3d.detail ? '：' + loc3d.detail : ''}`,
              map_name: state.map_name
            }
          }
          if (loc3d.map_loading) {
            return {
              succeed: false,
              error: 'loc3d_busy',
              message: '3D 定位节点正在加载地图，请等待完成后重试',
              map_name: state.map_name
            }
          }
          if (loc3dDebug.rejectMessage) {
            const msg = loc3dDebug.rejectMessage
            return {
              succeed: false,
              error: 'loc3d_rejected',
              message: `3D 定位节点拒绝加载：${msg}`,
              map_name: state.map_name
            }
          }

          const oldEpoch = loc3d.map_epoch
          loc3d.seq += 1
          const switchId = `sw3d_${Date.now()}_${loc3d.seq}`
          loc3d.switch_active = true
          loc3d.switch_state = 'loading'
          loc3d.switch_id = switchId
          loc3d.target_map_entry = target
          loc3d.target_map_name = entry.projectName
          loc3d.target_map_path = entry.projectPath
          loc3d.old_epoch = oldEpoch
          loc3d.index_saved = false
          loc3d.switch_error = ''
          loc3d.switch_message = '已提交 3D 地图加载请求，等待定位节点生效'
          loc3d.map_loading = true
          loc3d.phase = PHASE_CODES.LOADING_MAP
          loc3d.phase_name = 'LOADING_MAP'
          loc3d.last_map_error = ''
          loc3d.detail = 'loading 3d map'
          loc3d.updated_at_ms = Date.now()

          if (loc3d.timer) clearTimeout(loc3d.timer)
          const delay = Math.max(0, Number(loc3dDebug.delayMs) || 0)
          loc3d.timer = setTimeout(() => {
            loc3d.timer = null
            loc3d.map_loading = false
            loc3d.updated_at_ms = Date.now()
            if (loc3dDebug.enterError) {
              loc3d.switch_active = false
              loc3d.index_saved = true
              loc3d.phase = PHASE_CODES.ERROR
              loc3d.phase_name = 'ERROR'
              loc3d.last_map_error = loc3dDebug.enterError
              loc3d.detail = loc3dDebug.enterError
              loc3d.switch_state = 'error'
              loc3d.switch_error = 'loc3d_node_error'
              loc3d.switch_message = `3D 定位节点异常：${loc3dDebug.enterError}`
              return
            }
            if (loc3dDebug.timeoutError) {
              loc3d.switch_active = false
              loc3d.index_saved = true
              loc3d.phase = loc3d.map_ready ? PHASE_CODES.TRACKING : PHASE_CODES.WAITING_MAP
              loc3d.phase_name = loc3d.map_ready ? 'TRACKING' : 'WAITING_MAP'
              loc3d.detail = loc3dDebug.timeoutError
              loc3d.switch_state = 'timeout'
              loc3d.switch_error = 'loc3d_load_timeout'
              loc3d.switch_message = `3D 地图加载超时：${loc3dDebug.timeoutError}`
              return
            }
            if (loc3dDebug.failError) {
              loc3d.switch_active = false
              loc3d.index_saved = true
              loc3d.phase = loc3d.map_ready ? PHASE_CODES.TRACKING : PHASE_CODES.WAITING_MAP
              loc3d.phase_name = loc3d.map_ready ? 'TRACKING' : 'WAITING_MAP'
              loc3d.last_map_error = loc3dDebug.failError
              loc3d.detail = 'prepare failed; previous map retained'
              loc3d.switch_state = 'failed'
              loc3d.switch_error = 'loc3d_load_failed'
              loc3d.switch_message = `3D 地图加载失败（已保留原启动索引）：${loc3dDebug.failError}`
              return
            }

            // 模拟安装生效：map_epoch 递增，进入 WAITING_INITIAL_POSE，随后切 2D 路网并写 map.json
            loc3d.map_epoch = oldEpoch + 1
            loc3d.map_ready = true
            loc3d.active_map_name = entry.projectName
            loc3d.active_map_path = entry.projectPath
            loc3d.last_map_error = ''
            loc3d.phase = PHASE_CODES.WAITING_INITIAL_POSE
            loc3d.phase_name = 'WAITING_INITIAL_POSE'
            loc3d.initialized = false
            loc3d.health_available = false
            loc3d.detail = 'map ready, waiting initial pose'

            const loaded = loadMapFile(target)
            if (!loaded.ok) {
              loc3d.switch_active = false
              loc3d.switch_state = 'failed'
              loc3d.switch_error = 'map_2d_reload_failed'
              loc3d.switch_message = `3D 定位地图已加载，但 2D 路网重载失败：${loaded.message}`
              return
            }
            state.map_name = loaded.name
            const savedIdx = writeStrictMapIndex(entry, loaded.name)
            loc3d.switch_active = false
            loc3d.index_saved = savedIdx
            if (!savedIdx) {
              loc3d.switch_state = 'index_save_failed'
              loc3d.switch_error = 'index_write_failed'
              loc3d.switch_message = '运行地图已切换，启动选择未保存'
            } else {
              loc3d.switch_state = 'succeeded'
              loc3d.switch_error = ''
              loc3d.switch_message = '3D 地图已生效，请确认或设置初始位姿'
            }
          }, delay)

          return {
            succeed: true,
            accepted: true,
            status: 'loading',
            switch_id: switchId,
            map_name: state.map_name,
            target_map_name: target,
            target_project_name: entry.projectName,
            target_project_path: entry.projectPath,
            old_epoch: oldEpoch,
            localization_mode: locMode,
            reloaded: false,
            changed: false,
            need_relocalize: true,
            loc3d_reloaded: false,
            loc3d_switch_pending: true,
            message: '已提交 3D 地图加载请求，正在等待定位节点生效'
          }
        }
      }

      const loaded = loadMapFile(target)
      if (!loaded.ok) {
        return { succeed: false, error: loaded.error, message: loaded.message, map_name: state.map_name }
      }
      state.map_name = loaded.name
      const savedIdx = writeStrictMapIndex(entry, loaded.name)
      const switched = prevName !== loaded.name
      return {
        succeed: true,
        status: savedIdx ? 'reloaded' : 'index_save_failed',
        map_name: state.map_name,
        localization_mode: locMode,
        reloaded: true,
        changed: loaded.changed,
        need_relocalize: switched,
        index_saved: savedIdx,
        loc3d_reloaded: false,
        loc3d_switch_pending: false,
        ...(!savedIdx ? { error: 'index_write_failed', message: '运行地图已切换，启动选择未保存' } : {})
      }
    }
    case 'map_index': {
      if (loc3dDebug.mapIndexInvalidResponse) {
        return {}
      }
      const target = String(p.name || '').trim()
      if (loc3d.switch_active) {
        return { succeed: false, error: 'loc3d_switch_in_progress', message: '3D 地图正在切换中，禁止写入启动索引' }
      }
      const entry = resolveMapEntry(target)
      if (!entry.ok) {
        return { succeed: false, error: entry.error, message: entry.message }
      }
      if (state.localization_mode === '3d') {
        if (!entry.is3dPackage) {
          return { succeed: false, error: 'map_mode_mismatch', message: '当前为 3D 定位模式，禁止保存 2D 地图为启动选择' }
        }
        const match =
          loc3d.available &&
          loc3d.phase_name !== 'ERROR' &&
          !loc3d.map_loading &&
          loc3d.map_ready &&
          loc3d.active_map_name === entry.projectName &&
          loc3d.active_map_path === entry.projectPath &&
          !loc3d.last_map_error
        if (!match) {
          return { succeed: false, error: 'active_map_mismatch', message: '当前定位活动地图与目标地图不一致，拒绝写入启动索引' }
        }
      }
      const ok = writeStrictMapIndex(entry, entry.name)
      if (!ok) {
        return { succeed: false, error: 'index_write_failed', message: '运行地图已切换，启动选择未保存' }
      }
      if (loc3d.target_map_entry === entry.name || loc3d.switch_state === 'index_save_failed') {
        loc3d.switch_state = 'succeeded'
        loc3d.index_saved = true
        loc3d.switch_error = ''
        loc3d.switch_message = '启动选择已保存'
      }
      loc3d.updated_at_ms = Date.now()
      return { succeed: true, index_saved: true, map_name: entry.name, message: '已保存下次启动使用的地图索引' }
    }
    case 'map_mode': {
      const normalized = String(p.mode || '').trim().toLowerCase()
      if (normalized !== '2d' && normalized !== '3d') {
        return { succeed: false, error: 'invalid_localization_mode', message: '定位模式仅支持 2d 或 3d', map_name: state.map_name }
      }
      if (loc3d.switch_active) {
        return { succeed: false, error: 'loc3d_switch_in_progress', message: '3D 地图切换进行中，禁止切换定位模式', map_name: state.map_name }
      }
      if (isMoving()) {
        return { succeed: false, error: 'robot_moving', message: '车辆运动中，禁止切换定位模式', map_name: state.map_name }
      }
      if (currentRoutes.routes && currentRoutes.routes !== 'TEMP_DEFAULT') {
        return { succeed: false, error: 'route_busy', message: '车端路线执行中，禁止切换定位模式', map_name: state.map_name }
      }
      if (!writeLocalizationMode(normalized)) {
        return { succeed: false, error: 'write_failed', message: '写入 map_mode.json 失败', map_name: state.map_name }
      }
      state.localization_mode = normalized
      const curEntry = resolveMapEntry(state.map_name)
      const mapCompatible = curEntry.ok && (normalized === '3d' ? curEntry.is3dPackage : !curEntry.is3dPackage)
      return {
        succeed: true,
        mode: normalized,
        localization_mode: normalized,
        map_name: state.map_name,
        map_compatible: mapCompatible
      }
    }
    case 'localize': {
      if (p.target === 'pose') {
        const x = Number(p.poseX)
        const y = Number(p.poseY)
        const th = Number(p.poseTh)
        if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(th)) {
          state.pose = [x, y, th]
          let closeToTruth = true
          if (Array.isArray(state.true_pose) && state.true_pose.length >= 3) {
            const dist = Math.hypot(x - state.true_pose[0], y - state.true_pose[1])
            const dth = Math.abs((((th - state.true_pose[2]) + 180) % 360 + 360) % 360 - 180)
            closeToTruth = dist <= 500 && dth <= 15
            if (closeToTruth) {
              state.true_pose = null
              state.alarm = 'normal'
              state.score = 0.96
            } else {
              state.score = 0.25
              if (state.localization_mode !== '3d') state.alarm = 'lost'
            }
          }
          if (
            state.localization_mode === '3d' &&
            loc3d.available &&
            loc3d.map_ready &&
            !loc3d.map_loading &&
            loc3d.phase_name !== 'ERROR' &&
            loc3d.phase_name !== 'WAITING_SENSORS'
          ) {
            if (closeToTruth) {
              loc3d.phase = PHASE_CODES.TRACKING
              loc3d.phase_name = 'TRACKING'
              loc3d.initialized = true
              loc3d.health_available = true
              loc3d.detail = 'localization health is available'
            } else {
              loc3d.phase = PHASE_CODES.WAITING_INITIAL_POSE
              loc3d.phase_name = 'WAITING_INITIAL_POSE'
              loc3d.initialized = false
              loc3d.health_available = false
              loc3d.detail = 'initial pose did not converge to map'
            }
            loc3d.updated_at_ms = Date.now()
          }
          console.log(`【mock车】localize pose=${x},${y},${th} converged=${closeToTruth}`)
        }
      }
      break
    }
    default:
      console.log(`【mock车】未识别 action=${action}，仍返回成功`)
  }
  // 真车控制类端点统一只回 {"succeed":true}（无执行结果反馈）
  return { succeed: true }
}

// ---- HTTP ----
function sendJson(res, code, obj) {
  const body = JSON.stringify(obj)
  res.writeHead(code, {
    'Content-Type': 'application/json; charset=utf-8',
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Headers': 'Content-Type, Authorization',
    'Access-Control-Allow-Methods': 'GET,POST,OPTIONS'
  })
  res.end(body)
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url || '/', `http://${req.headers.host || 'localhost'}`)
  const path = url.pathname

  if (req.method === 'OPTIONS') return sendJson(res, 200, {})

  if (req.method === 'GET' && path === '/api/state') return sendJson(res, 200, statePayload())
  if (req.method === 'GET' && path === '/api/localization/state') {
    if (state.localization_mode === '3d' && !loc3d.active_map_path && state.map_name) {
      syncLoc3dBaselineFromCurrentMap()
    }
    return sendJson(res, 200, {
      succeed: true,
      localization_mode: state.localization_mode,
      map_name: state.map_name,
      ...loc3dPayload()
    })
  }
  if (req.method === 'GET' && path === '/api/calibration/status') {
    return sendJson(res, 200, calibrationPayload())
  }
  if (
    req.method === 'POST' &&
    (path === '/api/calibration/start' ||
      path === '/api/calibration/stop' ||
      path === '/api/calibration/reset' ||
      path === '/api/calibration/apply_lidar3d' ||
      path === '/api/debug/calibration')
  ) {
    let body = ''
    req.on('data', (c) => (body += c))
    req.on('end', () => {
      let p = {}
      try {
        p = body ? JSON.parse(body) : {}
      } catch {
        /* ignore */
      }
      if (path === '/api/calibration/start') {
        return sendJson(res, 200, startMockCalibration(p))
      }
      if (path === '/api/calibration/stop') {
        stopMockCalibration(String(p.reason || 'stopped_by_user'))
        return sendJson(res, 200, { succeed: true, status: calibrationPayload() })
      }
      if (path === '/api/calibration/reset') {
        if (mockCal.running) return sendJson(res, 200, { succeed: false, error: 'calibration_running' })
        mockCal.phase = 'idle'
        mockCal.state = 'CalInit'
        mockCal.active_step = ''
        mockCal.sub_phase = ''
        mockCal.progress_pct = 0
        mockCal.countdown_sec = 0
        mockCal.fail_code = ''
        mockCal.fail_reason = ''
        mockCal.pending_lidar3d_apply = false
        mockCal.pending_lidar3d_kind = ''
        mockCal.metrics.lidar3d = {}
        return sendJson(res, 200, { succeed: true, status: calibrationPayload() })
      }
      if (path === '/api/calibration/apply_lidar3d') {
        if (mockCal.running) return sendJson(res, 200, { succeed: false, error: 'calibration_running' })
        if (!mockCal.pending_lidar3d_apply) return sendJson(res, 200, { succeed: false, error: 'no_pending_lidar3d_result' })
        if (mockCal.pending_lidar3d_kind === 'yaw') {
          mockCal.lidar3dExt.delta_yaw_deg = mockCal.pendingLidar3d.dyaw
        } else {
          mockCal.lidar3dExt.delta_x_m = mockCal.pendingLidar3d.dx
          mockCal.lidar3dExt.delta_y_m = mockCal.pendingLidar3d.dy
          mockCal.lidar3dExt.delta_yaw_deg = mockCal.pendingLidar3d.dyaw
        }
        mockCal.pending_lidar3d_apply = false
        if (mockCal.metrics.lidar3d) mockCal.metrics.lidar3d.applied = true
        return sendJson(res, 200, { succeed: true, restart_required: true, status: calibrationPayload() })
      }
      // /api/debug/calibration
      if (p.reset) {
        stopMockCalibration('debug_reset')
        mockCal.phase = 'idle'
        mockCal.fail_code = ''
        mockCal.fail_reason = ''
        mockCal.pending_lidar3d_apply = false
        mockCal.debug.stepMs = 900
        mockCal.debug.laser2dNodeReady = true
        mockCal.debug.lidar3dPoseReady = true
        mockCal.debug.failStep = ''
      }
      if (p.step_ms !== undefined) mockCal.debug.stepMs = Math.max(80, Number(p.step_ms) || 900)
      if (p.laser2d_node_ready !== undefined) mockCal.debug.laser2dNodeReady = !!p.laser2d_node_ready
      if (p.lidar3d_pose_ready !== undefined) mockCal.debug.lidar3dPoseReady = !!p.lidar3d_pose_ready
      if (p.fail_step !== undefined) mockCal.debug.failStep = String(p.fail_step || '')
      if (p.fail_code !== undefined) mockCal.debug.failCode = String(p.fail_code || 'calibration_failed')
      if (p.fail_reason !== undefined) mockCal.debug.failReason = String(p.fail_reason || 'mock injected failure')
      if (p.auto_mode !== undefined) state.auto_mode = !!p.auto_mode
      return sendJson(res, 200, { succeed: true, status: calibrationPayload(), debug: { ...mockCal.debug } })
    })
    return
  }
  if (req.method === 'GET' && path === '/api/map') {
    return sendJson(res, 200, { name: state.map_name, data: mapData })
  }
  if (req.method === 'GET' && path === '/api/params') return sendJson(res, 200, paramsPayload())

  if (req.method === 'POST' && path === '/api/config') {
    let body = ''
    req.on('data', (c) => (body += c))
    req.on('end', () => {
      let payload = {}
      try {
        payload = body ? JSON.parse(body) : {}
      } catch {
        /* ignore */
      }
      sendJson(res, 200, applyConfig(payload))
    })
    return
  }

  // 调试端点（仅供联调测试）：注入 3D 定位异步切图与 Traverse 状态
  if (req.method === 'POST' && path === '/api/debug/loc3d') {
    let body = ''
    req.on('data', (c) => (body += c))
    req.on('end', () => {
      let p = {}
      try {
        p = body ? JSON.parse(body) : {}
      } catch {
        /* ignore */
      }
      if (p.reset) {
        if (loc3d.timer) {
          clearTimeout(loc3d.timer)
          loc3d.timer = null
        }
        loc3d.available = true
        loc3d.phase = PHASE_CODES.TRACKING
        loc3d.phase_name = 'TRACKING'
        loc3d.map_loading = false
        loc3d.map_ready = true
        loc3d.initialized = true
        loc3d.health_available = true
        loc3d.last_map_error = ''
        loc3d.detail = 'localization health is available'
        loc3d.switch_active = false
        loc3d.switch_state = 'idle'
        loc3d.switch_id = ''
        loc3d.target_map_entry = ''
        loc3d.target_map_name = ''
        loc3d.target_map_path = ''
        loc3d.index_saved = true
        loc3d.switch_error = ''
        loc3d.switch_message = ''
        loc3dDebug.delayMs = 250
        loc3dDebug.rejectMessage = ''
        loc3dDebug.failError = ''
        loc3dDebug.enterError = ''
        loc3dDebug.timeoutError = ''
        loc3dDebug.indexSaveFailed = false
        loc3dDebug.mapIndexInvalidResponse = false
        syncLoc3dBaselineFromCurrentMap()
      }
      if (p.delay_ms !== undefined) loc3dDebug.delayMs = Math.max(0, Number(p.delay_ms) || 0)
      if (p.reject_message !== undefined) loc3dDebug.rejectMessage = String(p.reject_message || '')
      if (p.fail_error !== undefined) loc3dDebug.failError = String(p.fail_error || '')
      if (p.enter_error !== undefined) loc3dDebug.enterError = String(p.enter_error || '')
      if (p.timeout_error !== undefined) loc3dDebug.timeoutError = String(p.timeout_error || '')
      if (p.index_save_failed !== undefined) loc3dDebug.indexSaveFailed = !!p.index_save_failed
      if (p.map_index_invalid_response !== undefined) loc3dDebug.mapIndexInvalidResponse = !!p.map_index_invalid_response
      if (p.available !== undefined) loc3d.available = !!p.available
      if (p.map_loading !== undefined) loc3d.map_loading = !!p.map_loading
      if (p.map_ready !== undefined) loc3d.map_ready = !!p.map_ready
      if (p.initialized !== undefined) loc3d.initialized = !!p.initialized
      if (p.health_available !== undefined) loc3d.health_available = !!p.health_available
      if (p.phase_name !== undefined) {
        loc3d.phase_name = String(p.phase_name || '')
        if (Object.prototype.hasOwnProperty.call(PHASE_CODES, loc3d.phase_name)) {
          loc3d.phase = PHASE_CODES[loc3d.phase_name]
        }
      }
      if (p.last_map_error !== undefined) loc3d.last_map_error = String(p.last_map_error || '')
      if (p.detail !== undefined) loc3d.detail = String(p.detail || '')
      if (p.omit_localization_state !== undefined) state.omitLocalizationState = !!p.omit_localization_state
      loc3d.updated_at_ms = Date.now()
      sendJson(res, 200, { succeed: true, localization_state: loc3dPayload(), debug: { ...loc3dDebug } })
    })
    return
  }

  // 调试端点（仅供联调测试）：直接改内存状态，模拟低电量/告警/充电等场景
  if (req.method === 'POST' && path === '/api/debug/state') {
    let body = ''
    req.on('data', (c) => (body += c))
    req.on('end', () => {
      let p = {}
      try {
        p = body ? JSON.parse(body) : {}
      } catch {
        /* ignore */
      }
      if (p.battery !== undefined) state.battery = Number(p.battery)
      if (p.score !== undefined) state.score = Number(p.score)
      if (p.mode !== undefined) state.mode = String(p.mode)
      if (p.substatus !== undefined) state.substatus = String(p.substatus)
      if (Array.isArray(p.vel) && p.vel.length >= 3) {
        state.vel = [Number(p.vel[0]) || 0, Number(p.vel[1]) || 0, Number(p.vel[2]) || 0]
      }
      if (Array.isArray(p.pose) && p.pose.length >= 3) {
        state.pose = [Number(p.pose[0]) || 0, Number(p.pose[1]) || 0, Number(p.pose[2]) || 0]
      }
      if (p.true_pose === null) {
        state.true_pose = null
      } else if (Array.isArray(p.true_pose) && p.true_pose.length >= 3) {
        state.true_pose = [Number(p.true_pose[0]) || 0, Number(p.true_pose[1]) || 0, Number(p.true_pose[2]) || 0]
      }
      if (p.steer_angle !== undefined) state.steer_angle = Number(p.steer_angle) || 0
      if (p.wheel_speed !== undefined) state.wheel_speed = Number(p.wheel_speed) || 0
      if (p.omitSteer !== undefined) state.omitSteer = !!p.omitSteer
      if (p.omitPalletDetect !== undefined) state.omitPalletDetect = !!p.omitPalletDetect
      if (p.pallet_detect !== undefined) {
        if (p.pallet_detect === null) {
          state.palletDetect = null
        } else if (typeof p.pallet_detect === 'object') {
          state.palletDetectSeq += 1
          state.palletDetect = {
            version: Number(p.pallet_detect.version) || state.palletDetectSeq,
            updated_ms: Number(p.pallet_detect.updated_ms) || Date.now(),
            active: Boolean(p.pallet_detect.active),
            source: String(p.pallet_detect.source || 'get_pallet'),
            stage: String(p.pallet_detect.stage || 'PalletObserve'),
            frame: String(p.pallet_detect.frame || 'map'),
            source_frame: String(p.pallet_detect.source_frame || 'odom'),
            filtered: Boolean(p.pallet_detect.filtered),
            sample_count: Number(p.pallet_detect.sample_count) || 0,
            need_frames: Number(p.pallet_detect.need_frames) || 10,
            pallet_width: Number(p.pallet_detect.pallet_width) || 1000,
            pallet_length: Number(p.pallet_detect.pallet_length) || 0,
            ...(p.pallet_detect.pose ? { pose: p.pallet_detect.pose } : {}),
            ...(p.pallet_detect.raw_pose ? { raw_pose: p.pallet_detect.raw_pose } : {}),
            ...(p.pallet_detect.raw_local ? { raw_local: p.pallet_detect.raw_local } : {}),
            ...(Array.isArray(p.pallet_detect.raw_samples) ? { raw_samples: p.pallet_detect.raw_samples } : {}),
            ...(Array.isArray(p.pallet_detect.ref_line) ? { ref_line: p.pallet_detect.ref_line } : {}),
            ...(p.pallet_detect.time_sync && typeof p.pallet_detect.time_sync === 'object' ? { time_sync: p.pallet_detect.time_sync } : {})
          }
        }
      }
      if (p.alarm !== undefined) {
        state.alarm = String(p.alarm)
        if (state.alarm === 'normal' && p.truck_state === undefined) {
          state.truck_state = 'none'
          state.omitTruckState = false
        }
      }
      if (p.truck_state !== undefined) {
        const ts = String(p.truck_state)
        state.truck_state = TRUCK_STATES.has(ts) ? ts : 'none'
      }
      if (p.omitTruckState !== undefined) state.omitTruckState = !!p.omitTruckState
      if (p.charing !== undefined) state.charing = !!p.charing
      if (p.motor !== undefined) state.motor = !!p.motor
      if (p.omitForkDis !== undefined) state.omitForkDis = !!p.omitForkDis
      if (p.fork_cur_dis !== undefined) state.fork_cur_dis = Number(p.fork_cur_dis)
      if (p.fork_height !== undefined) state.fork_height = Number(p.fork_height)
      if (p.loaded !== undefined) state.loaded = !!p.loaded
      if (p.pallet_left !== undefined) state.pallet_left = !!p.pallet_left
      if (p.pallet_right !== undefined) state.pallet_right = !!p.pallet_right
      if (p.omitLoadState !== undefined) state.omitLoadState = !!p.omitLoadState
      if (p.auto_mode !== undefined) state.auto_mode = !!p.auto_mode
      if (p.omitAutoMode !== undefined) state.omitAutoMode = !!p.omitAutoMode
      if (Array.isArray(p.input)) {
        state.input = p.input.map((bit) => (bit ? 1 : 0))
      }
      if (p.clearFaults) {
        state.activeFaults = []
        state.taskError = null
        state.omitFaults = false
        state.driverStatus = { system_status: 'Normal...', system_error_code: 0 }
        state.omitDriverStatus = false
      }
      if (p.omitFaults !== undefined) state.omitFaults = !!p.omitFaults
      if (p.omitDriverStatus !== undefined) state.omitDriverStatus = !!p.omitDriverStatus
      if (p.driver_status !== undefined) {
        if (p.driver_status === null) {
          state.omitDriverStatus = true
        } else if (typeof p.driver_status === 'object') {
          state.omitDriverStatus = false
          state.driverStatus = {
            system_status: String(p.driver_status.system_status ?? ''),
            system_error_code: Math.max(0, Math.floor(Number(p.driver_status.system_error_code) || 0))
          }
        }
      }
      if (Array.isArray(p.active_faults)) {
        state.activeFaults = p.active_faults
          .filter((x) => x && typeof x === 'object' && x.code)
          .map((x) => ({
            code: String(x.code),
            source: String(x.source || 'runtime'),
            level: Number(x.level) || 2,
            detail: String(x.detail || ''),
            ts: String(x.ts || fmtNow())
          }))
      }
      if (p.task_error !== undefined) {
        if (p.task_error === null) {
          state.taskError = null
        } else if (typeof p.task_error === 'object' && p.task_error.code) {
          setMockTaskError(
            p.task_error.code,
            p.task_error.detail || '',
            p.task_error.level || 2,
            p.task_error.ts || ''
          )
        }
      }
      console.log(
        `【mock车】debug/state battery=${state.battery} alarm=${alarmOf()} truck_state=${state.truck_state} charing=${state.charing} faults=${state.activeFaults.length}/${state.taskError ? state.taskError.code : 'none'}`
      )
      sendJson(res, 200, {
        succeed: true,
        battery: state.battery,
        score: state.score,
        pose: [...state.pose],
        true_pose: state.true_pose ? [...state.true_pose] : null,
        steer_angle: state.omitSteer ? undefined : Number(state.steer_angle.toFixed(2)),
        wheel_speed: state.omitSteer ? undefined : Number(state.wheel_speed.toFixed(1)),
        pallet_detect: state.omitPalletDetect ? undefined : state.palletDetect,
        alarm: alarmOf(),
        truck_state: state.truck_state,
        charing: state.charing,
        loaded: state.omitLoadState ? undefined : !!state.loaded,
        pallet_left: state.omitLoadState ? undefined : !!state.pallet_left,
        pallet_right: state.omitLoadState ? undefined : !!state.pallet_right,
        auto_mode: state.omitAutoMode ? undefined : !!state.auto_mode,
        driver_status: state.omitDriverStatus ? undefined : { ...state.driverStatus },
        faults: state.omitFaults
          ? undefined
          : {
              active: activeFaultsPayload(),
              task_error: state.taskError,
              last_route_result: state.lastRouteResult
            }
      })
    })
    return
  }

  if (req.method === 'POST' && path.startsWith('/api/control/')) {
    const action = decodeURIComponent(path.slice('/api/control/'.length))
    let body = ''
    req.on('data', (c) => (body += c))
    req.on('end', () => {
      let payload = {}
      try {
        payload = body ? JSON.parse(body) : {}
      } catch {
        /* ignore */
      }
      sendJson(res, 200, handleControl(action, payload))
    })
    return
  }

  sendJson(res, 404, { succeed: false, error: 'not_found', path })
})

// ---- 最小 WebSocket 服务端（仅服务端发文本帧 + 收 close/ping）----
const WS_MAGIC = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'

function wsAccept(key) {
  return crypto.createHash('sha1').update(key + WS_MAGIC).digest('base64')
}

function encodeTextFrame(str) {
  const payload = Buffer.from(str, 'utf8')
  const len = payload.length
  let header
  if (len < 126) {
    header = Buffer.from([0x81, len])
  } else if (len < 65536) {
    header = Buffer.alloc(4)
    header[0] = 0x81
    header[1] = 126
    header.writeUInt16BE(len, 2)
  } else {
    header = Buffer.alloc(10)
    header[0] = 0x81
    header[1] = 127
    header.writeBigUInt64BE(BigInt(len), 2)
  }
  return Buffer.concat([header, payload])
}

server.on('upgrade', (req, socket) => {
  const url = req.url || ''
  if (!url.startsWith('/ws/high') && !url.startsWith('/ws/low')) {
    socket.destroy()
    return
  }
  const key = req.headers['sec-websocket-key']
  if (!key) {
    socket.destroy()
    return
  }
  socket.write(
    'HTTP/1.1 101 Switching Protocols\r\n' +
      'Upgrade: websocket\r\n' +
      'Connection: Upgrade\r\n' +
      `Sec-WebSocket-Accept: ${wsAccept(key)}\r\n\r\n`
  )
  socket.setNoDelay(true)

  const kind = url.startsWith('/ws/high') ? 'high' : 'low'
  console.log(`【mock车】WS /ws/${kind} 客户端已连接`)
  // 真车推送频率：high 10Hz / low 1Hz；入站数据忽略
  const timer = setInterval(() => {
    const frame = encodeTextFrame(JSON.stringify(kind === 'high' ? highPayload() : lowPayload()))
    if (!socket.destroyed) socket.write(frame)
  }, kind === 'high' ? 100 : 1000)

  socket.on('data', () => {})
  socket.on('close', () => clearInterval(timer))
  socket.on('error', () => clearInterval(timer))
})

server.listen(PORT, HOST, () => {
  console.log(`[mock-jarvis] http://${HOST}:${PORT} 已就绪（模拟车端，无实车）`)
})

// 建图录包的 TCP 模拟。帧格式：#$<长度>##<JSON>~$。核对点 G 未对照真车。
const TCP_PORT = Number(process.env.MOCK_JARVIS_TCP_PORT || 7273)
let scanName = ''
const tcp = net.createServer((socket) => {
  let buf = ''
  socket.on('data', (chunk) => {
    buf += chunk.toString('utf8')
    while (true) {
      const head = buf.indexOf('#$')
      if (head < 0) return
      const mid = buf.indexOf('##', head + 2)
      if (mid < 0) return
      const len = Number(buf.slice(head + 2, mid))
      if (!Number.isFinite(len)) { buf = ''; return }
      const start = mid + 2
      if (buf.length < start + len + 2) return
      const body = buf.slice(start, start + len)
      buf = buf.slice(start + len + 2)
      let packet = {}
      try { packet = JSON.parse(body) } catch { packet = {} }
      const cmd = packet['#CMD#']
      let reply = { '#CMD#': cmd, ok: true }
      if (cmd === 'UmConnect') {
        reply.ok = packet.user === 'test' && packet.password === 'test'
      } else if (cmd === 'UmMapping') {
        scanName = packet.flag ? String(packet.name || '') : ''
      } else if (cmd === 'UmGetMappingState') {
        reply.flag = scanName !== ''
        reply.name = scanName
      } else if (cmd === 'UmGetMapName') {
        const entry = resolveMapEntry(robotState.mapName)
        if (entry.ok && entry.isPackage) {
          const assetId = robotState.mapName.split('/')[0]
          const compatName = `${COMPAT_3D_MAP_PREFIX}${assetId}.json`
          try {
            const compatPath = path.join(MAP_DIR, compatName)
            const tmp = path.join(MAP_DIR, `.compat_${process.pid}_${Date.now()}.tmp`)
            try { fs.linkSync(entry.map2dPath, tmp) } catch { fs.copyFileSync(entry.map2dPath, tmp) }
            fs.renameSync(tmp, compatPath)
          } catch {}
          reply = { '#CMD#': 'UmGetMapName', name: compatName, map_entry: robotState.mapName, is_3d: entry.is3dPackage }
        } else {
          reply = { '#CMD#': 'UmGetMapName', name: robotState.mapName }
        }
      } else if (cmd === 'UmGetMap') {
        const entry = resolveMapEntry(robotState.mapName)
        if (entry.ok && fs.existsSync(entry.map2dPath)) {
          try {
            const parsed = JSON.parse(fs.readFileSync(entry.map2dPath, 'utf8'))
            reply = { '#CMD#': 'UmGetMap', ...parsed }
          } catch {}
        }
      }
      const text = JSON.stringify(reply)
      socket.write(`#$${text.length}##${text}~$`)
    }
  })
})
tcp.listen(TCP_PORT, HOST, () => {
  console.log(`[mock-jarvis] tcp://${HOST}:${TCP_PORT} 建图录包模拟`)
})
