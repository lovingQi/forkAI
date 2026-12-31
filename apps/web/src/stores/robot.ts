import { markRaw } from 'vue'
import { defineStore } from 'pinia'
import { RobotWs } from '@/api/ws'
import { getState, getMap, getParamsInfo } from '@/api/http'
import { getActiveMapPointProfiles, type PointCraftProfile } from '@/hmi/api/hmi'
import type { VehicleCalibrationSnapshot } from '@/api/calibration'
import { config } from '@/config'
import {
  emptyVehicleFaults,
  parseDirectDriver,
  parseDriverStatus,
  parseVehicleFaults,
  type DirectDriverSnapshot,
  type DriverStatus,
  type VehicleFaultItem,
  type VehicleFaults
} from '@/utils/faults'
import { VALID_TRUCK_STATES, type TruckState } from '@/utils/truckState'
import {
  palletDetectEqual,
  parsePalletDetect,
  type PalletDetectSnapshot
} from '@/utils/pallet'

export type { DirectDriverSnapshot, DriverStatus, PalletDetectSnapshot, TruckState, VehicleFaults }

export interface Point {
  x: number
  y: number
}

export interface LaserGroup {
  name: string
  /** 紧凑平面坐标数组 [x0, y0, x1, y1, ...]，避免每帧分配数千个 {x, y} 对象 */
  coords: Float32Array
}

export interface RobotSize {
  width: number
  length: number
  length_front: number
  length_rear: number
}

export interface LocalizationStateSnapshot {
  available: boolean
  phase: number
  phaseName: string
  scanSeen: boolean
  odomAvailable: boolean
  mapLoading: boolean
  mapReady: boolean
  initialized: boolean
  healthAvailable: boolean
  mapEpoch: number
  activeMapName: string
  activeMapPath: string
  lastMapError: string
  detail: string
  updatedAtMs: number
  switchState: 'idle' | 'loading' | 'succeeded' | 'failed' | 'error' | 'timeout' | 'index_save_failed' | string
  switchId: string
  targetMapEntry: string
  targetMapName: string
  targetMapPath: string
  oldEpoch: number
  indexSaved: boolean
  switchError: string
  switchMessage: string
}

function parseLocalizationState(raw: any): LocalizationStateSnapshot | null {
  if (!raw || typeof raw !== 'object') return null
  const rawPhase = raw.phase
  const parsedPhase =
    rawPhase !== undefined && rawPhase !== null && rawPhase !== '' && Number.isFinite(Number(rawPhase))
      ? Number(rawPhase)
      : -1
  return {
    available: Boolean(raw.available),
    phase: parsedPhase,
    phaseName: String(raw.phase_name ?? raw.phaseName ?? ''),
    scanSeen: Boolean(raw.scan_seen ?? raw.scanSeen),
    odomAvailable: Boolean(raw.odom_available ?? raw.odomAvailable),
    mapLoading: Boolean(raw.map_loading ?? raw.mapLoading),
    mapReady: Boolean(raw.map_ready ?? raw.mapReady),
    initialized: Boolean(raw.initialized),
    healthAvailable: Boolean(raw.health_available ?? raw.healthAvailable),
    mapEpoch: Number(raw.map_epoch ?? raw.mapEpoch) || 0,
    activeMapName: String(raw.active_map_name ?? raw.activeMapName ?? ''),
    activeMapPath: String(raw.active_map_path ?? raw.activeMapPath ?? ''),
    lastMapError: String(raw.last_map_error ?? raw.lastMapError ?? ''),
    detail: String(raw.detail ?? ''),
    updatedAtMs: Number(raw.updated_at_ms ?? raw.updatedAtMs) || 0,
    switchState: String(raw.switch_state ?? raw.switchState ?? 'idle'),
    switchId: String(raw.switch_id ?? raw.switchId ?? ''),
    targetMapEntry: String(raw.target_map_entry ?? raw.targetMapEntry ?? ''),
    targetMapName: String(raw.target_map_name ?? raw.targetMapName ?? ''),
    targetMapPath: String(raw.target_map_path ?? raw.targetMapPath ?? ''),
    oldEpoch: Number(raw.old_epoch ?? raw.oldEpoch) || 0,
    indexSaved: raw.index_saved !== undefined ? Boolean(raw.index_saved) : raw.indexSaved !== undefined ? Boolean(raw.indexSaved) : true,
    switchError: String(raw.switch_error ?? raw.switchError ?? ''),
    switchMessage: String(raw.switch_message ?? raw.switchMessage ?? '')
  }
}

function localizationStateEqual(a: LocalizationStateSnapshot | null, b: LocalizationStateSnapshot | null): boolean {
  if (a === b) return true
  if (!a || !b) return false
  return (
    a.available === b.available &&
    a.phase === b.phase &&
    a.phaseName === b.phaseName &&
    a.scanSeen === b.scanSeen &&
    a.odomAvailable === b.odomAvailable &&
    a.mapLoading === b.mapLoading &&
    a.mapReady === b.mapReady &&
    a.initialized === b.initialized &&
    a.healthAvailable === b.healthAvailable &&
    a.mapEpoch === b.mapEpoch &&
    a.activeMapName === b.activeMapName &&
    a.activeMapPath === b.activeMapPath &&
    a.lastMapError === b.lastMapError &&
    a.detail === b.detail &&
    a.switchState === b.switchState &&
    a.switchId === b.switchId &&
    a.targetMapEntry === b.targetMapEntry &&
    a.indexSaved === b.indexSaved &&
    a.switchError === b.switchError &&
    a.switchMessage === b.switchMessage
  )
}

function parseTriple(s?: string): [number, number, number] {
  if (!s) return [0, 0, 0]
  const parts = s.split(',').map((v) => parseFloat(v))
  return [parts[0] || 0, parts[1] || 0, parts[2] || 0]
}

let laserScratch = new Float32Array(4096)

function parsePointsToFloat32(s?: string): Float32Array {
  if (!s) return new Float32Array(0)
  const len = s.length
  let i = 0
  let count = 0
  while (i < len) {
    while (i < len && s.charCodeAt(i) <= 32) i++
    if (i >= len) break
    const start = i
    while (i < len && s.charCodeAt(i) > 32) i++
    const val = Number(s.slice(start, i))
    if (Number.isFinite(val)) {
      if (count >= laserScratch.length) {
        const grown = new Float32Array(laserScratch.length * 2)
        grown.set(laserScratch)
        laserScratch = grown
      }
      laserScratch[count++] = val
    }
  }
  const evenCount = count & ~1
  return evenCount > 0 ? laserScratch.slice(0, evenCount) : new Float32Array(0)
}

function strArrEqual(a: string[], b: string[]): boolean {
  if (a.length !== b.length) return false
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return false
  }
  return true
}

function desiredLaserIntervalMs(): number {
  if (typeof document !== 'undefined' && document.documentElement.dataset.hmiKiosk === '1') {
    return 300
  }
  return 200
}

function tripleChanged(a: [number, number, number], b: [number, number, number]): boolean {
  return a[0] !== b[0] || a[1] !== b[1] || a[2] !== b[2]
}

function pointsChanged(prev: Point[], raw: any[]): boolean {
  if (prev.length !== raw.length) return true
  for (let i = 0; i < raw.length; i++) {
    const p = raw[i]
    if (prev[i].x !== (Number(p?.x) || 0) || prev[i].y !== (Number(p?.y) || 0)) return true
  }
  return false
}

function shallowObjEqual(a: Record<string, any> | null | undefined, b: Record<string, any> | null | undefined): boolean {
  if (a === b) return true
  if (!a || !b) return false
  const ka = Object.keys(a)
  const kb = Object.keys(b)
  if (ka.length !== kb.length) return false
  for (let i = 0; i < ka.length; i++) {
    const k = ka[i]
    if (a[k] !== b[k]) return false
  }
  return true
}

function numArrEqual(a: number[], b: number[]): boolean {
  if (a.length !== b.length) return false
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return false
  }
  return true
}

function faultsEqual(a: VehicleFaults, b: VehicleFaults): boolean {
  if (a.active.length !== b.active.length) return false
  for (let i = 0; i < a.active.length; i++) {
    const x = a.active[i]
    const y = b.active[i]
    if (x.code !== y.code || x.source !== y.source || x.level !== y.level || x.detail !== y.detail || x.ts !== y.ts) {
      return false
    }
  }
  const ta = a.taskError
  const tb = b.taskError
  if (Boolean(ta) !== Boolean(tb)) return false
  if (ta && tb && (ta.seq !== tb.seq || ta.code !== tb.code || ta.detail !== tb.detail || ta.ts !== tb.ts || ta.level !== tb.level)) {
    return false
  }
  const ra = a.lastRouteResult
  const rb = b.lastRouteResult
  if (Boolean(ra) !== Boolean(rb)) return false
  if (ra && rb && (ra.seq !== rb.seq || ra.routes !== rb.routes || ra.state !== rb.state || ra.mode !== rb.mode || ra.ts !== rb.ts)) {
    return false
  }
  return true
}

let wsClient: RobotWs | null = null
let mapRefreshSeq = 0
let mapRefreshInFlight: Promise<void> | null = null
let pointProfilesSeq = 0
let lastMapRequestedName = ''
let lastMapFailedAt = 0
const MAP_RETRY_COOLDOWN_MS = 10_000
let loadInitialInFlight: Promise<void> | null = null
let laserConsumers = 0
let lastLaserParseAt = 0
/** 非响应式记录最近一次 available=true 的时间戳，仅跌落不可用时同步到 store 避免 1Hz 无效重绘 */
let lastLocSuccessAtRaw = 0

export const useRobotStore = defineStore('robot', {
  state: () => ({
    connected: false,
    name: '',
    ip: '',
    robotType: '',
    mode: '',
    status: '',
    mapName: '',
    localizationMode: '' as '' | '2d' | '3d',
    localizationState: null as LocalizationStateSnapshot | null,
    localizationStateReceivedAt: 0,
    lastLocStateSuccessAtMs: 0,
    calibration: null as VehicleCalibrationSnapshot | null,
    mapVersion: 0,
    mapListVersion: 0,
    score: 0,
    battery: 0,
    charging: false,
    ctrlMode: 0,
    safe: true,
    motor: false,
    alarm: 'normal',
    truckState: '' as TruckState,
    faults: emptyVehicleFaults() as VehicleFaults,
    faultsKnown: false,
    driverStatus: null as DriverStatus | null,
    directDriver: null as DirectDriverSnapshot | null,
    currentRoutes: {} as Record<string, any>,
    routesKnown: false,
    forkInfo: {} as Record<string, any>,
    io: { input: [] as number[], output: [] as number[], virtual: [] as number[] },
    vel: [0, 0, 0] as [number, number, number],
    steerAngle: null as number | null,
    wheelSpeed: null as number | null,
    pose: [0, 0, 0] as [number, number, number],
    poseKnown: false,
    laserGroups: markRaw([]) as LaserGroup[],
    laserNames: [] as string[],
    laserVersion: 0,
    pathPoints: [] as Point[],
    routePlan: { status: 'idle', version: 0, points: [] as Point[] },
    palletDetect: null as PalletDetectSnapshot | null,
    palletDismissedKey: '',
    clearances: [] as Point[],
    robotSize: { width: 0, length: 0, length_front: 0, length_rear: 0 } as RobotSize,
    map: markRaw({ name: '', data: null as any }),
    pointProfiles: markRaw({}) as Record<string, PointCraftProfile>,
    pointProfilesMapName: '',
    pointProfilesVersion: 0,
    paramsInfo: markRaw({}) as Record<string, Record<string, any>>,
    lastUpdate: 0,
    lastLowUpdate: 0
  }),

  getters: {
    directOnline(state): boolean {
      return Boolean(state.directDriver?.connected)
    },
    usingDirectFallback(state): boolean {
      return !state.connected && Boolean(state.directDriver?.connected)
    },
    effectiveDriverStatus(state): DriverStatus | null {
      if (state.connected) return state.driverStatus
      if (state.directDriver?.connected) {
        return {
          systemStatus: state.directDriver.systemStatus,
          systemErrorCode: state.directDriver.systemErrorCode
        }
      }
      return null
    },
    effectiveActiveFaults(state): VehicleFaultItem[] {
      if (state.connected) return state.faults.active
      if (state.directDriver?.connected) return state.directDriver.activeFaults
      return []
    },
    effectiveBattery(state): number | null {
      if (state.connected) {
        return state.battery == null ? null : Math.max(0, Math.min(100, Math.round(Number(state.battery))))
      }
      if (state.directDriver?.connected && state.directDriver.battery !== null) {
        return state.directDriver.battery
      }
      return null
    },
    /** 车端手自动模式：true=自动，false=手动，null=未知/离线（优先 fork_info.auto_mode，老车端兜底 input[22]） */
    autoMode(state): boolean | null {
      if (!state.connected) return null
      const fi = state.forkInfo
      if (fi && typeof fi.auto_mode === 'boolean') return fi.auto_mode
      const rtype = String(state.robotType || '').toLowerCase()
      const isForklift =
        rtype.includes('flt') || rtype.includes('fork') || Boolean(fi && Object.keys(fi).length > 0)
      if (isForklift && Array.isArray(state.io.input) && state.io.input.length > 22) {
        return Number(state.io.input[22]) === 0
      }
      return null
    },
    isManualMode(): boolean {
      return this.autoMode === false
    },
    visiblePalletDetect(state): PalletDetectSnapshot | null {
      const pd = state.palletDetect
      if (!pd) return null
      const key = `${pd.version}:${pd.updatedMs}`
      if (state.palletDismissedKey && key === state.palletDismissedKey) return null
      return pd
    }
  },

  actions: {
    applyDirectDriver(raw: unknown) {
      const parsed = parseDirectDriver(raw)
      if (!parsed) return
      const cur = this.directDriver
      if (
        cur &&
        cur.connected === parsed.connected &&
        cur.systemStatus === parsed.systemStatus &&
        cur.systemErrorCode === parsed.systemErrorCode &&
        cur.battery === parsed.battery &&
        cur.faultSystem === parsed.faultSystem &&
        cur.faultDriver === parsed.faultDriver &&
        cur.activeFaults.length === parsed.activeFaults.length
      ) {
        return
      }
      this.directDriver = parsed
    },

    applyHigh(msg: any) {
      if (msg.vel) {
        const nextVel = parseTriple(msg.vel)
        if (tripleChanged(this.vel, nextVel)) this.vel = nextVel
      }
      if (typeof msg.steer_angle === 'number' && Number.isFinite(msg.steer_angle)) {
        // 屏蔽 <0.05° 的编码器底噪抖动，避免无 GPU 车载屏 10Hz 重复重绘 SVG
        const quantized = Math.round(msg.steer_angle * 10) / 10
        if (this.steerAngle === null || Math.abs(this.steerAngle - quantized) >= 0.05) {
          this.steerAngle = quantized
        }
      } else if (msg.type === 'high') {
        if (this.steerAngle !== null) this.steerAngle = null
      }
      if (typeof msg.wheel_speed === 'number' && Number.isFinite(msg.wheel_speed)) {
        const quantizedV = Math.round(msg.wheel_speed)
        if (this.wheelSpeed === null || Math.abs(this.wheelSpeed - quantizedV) >= 1) {
          this.wheelSpeed = quantizedV
        }
      } else if (msg.type === 'high') {
        if (this.wheelSpeed !== null) this.wheelSpeed = null
      }
      if (msg.pose) {
        const nextPose = parseTriple(msg.pose)
        if (tripleChanged(this.pose, nextPose)) this.pose = nextPose
        if (!this.poseKnown) this.poseKnown = true
      }
      if (laserConsumers > 0 && msg.laser_data && Array.isArray(msg.laser_data.data)) {
        const now = performance.now()
        const minInterval = Math.max(80, desiredLaserIntervalMs() - 40)
        if (now - lastLaserParseAt >= minInterval) {
          lastLaserParseAt = now
          const groups: LaserGroup[] = []
          const names: string[] = []
          for (const g of msg.laser_data.data) {
            const name = typeof g?.name === 'string' ? g.name.trim() : ''
            groups.push({ name, coords: parsePointsToFloat32(g?.points) })
            names.push(name)
          }
          this.laserGroups = markRaw(groups)
          if (!strArrEqual(this.laserNames, names)) {
            this.laserNames = names
          }
          this.laserVersion += 1
        }
      }
      if (msg.path_points && Array.isArray(msg.path_points.points)) {
        const rawPath = msg.path_points.points
        if (pointsChanged(this.pathPoints, rawPath)) {
          this.pathPoints = markRaw(rawPath.map((p: any) => ({ x: Number(p?.x) || 0, y: Number(p?.y) || 0 })))
        }
      }
      if (msg.route_plan && typeof msg.route_plan === 'object') {
        const status = typeof msg.route_plan.status === 'string' ? msg.route_plan.status : 'idle'
        const version = Number(msg.route_plan.version) || 0
        const rawPts = Array.isArray(msg.route_plan.points) ? msg.route_plan.points : []
        if (
          this.routePlan.status !== status ||
          this.routePlan.version !== version ||
          this.routePlan.points.length !== rawPts.length
        ) {
          const points = rawPts.map((p: any) => ({ x: Number(p.x) || 0, y: Number(p.y) || 0 }))
          this.routePlan = markRaw({ status, version, points })
        }
      }
      if (msg.pallet_detect !== undefined) {
        const parsedPd = parsePalletDetect(msg.pallet_detect)
        const prevVer = this.palletDetect?.version || 0
        if (!parsedPd || (prevVer > 0 && parsedPd.version < prevVer)) {
          this.palletDismissedKey = ''
        }
        if (!palletDetectEqual(this.palletDetect, parsedPd)) {
          this.palletDetect = parsedPd ? markRaw(parsedPd) : null
        }
      } else if (msg.type === 'high' && this.palletDetect !== null) {
        this.palletDetect = null
        this.palletDismissedKey = ''
      }
      if (msg.clearances && Array.isArray(msg.clearances.points)) {
        const rawClr = msg.clearances.points
        if (pointsChanged(this.clearances, rawClr)) {
          this.clearances = markRaw(rawClr.map((p: any) => ({ x: Number(p?.x) || 0, y: Number(p?.y) || 0 })))
        }
      }
      if (msg.robot_size) {
        const w = msg.robot_size.width || 0
        const l = msg.robot_size.length || 0
        const lf = msg.robot_size.length_front || 0
        const lr = msg.robot_size.length_rear || 0
        if (
          this.robotSize.width !== w ||
          this.robotSize.length !== l ||
          this.robotSize.length_front !== lf ||
          this.robotSize.length_rear !== lr
        ) {
          this.robotSize = { width: w, length: l, length_front: lf, length_rear: lr }
        }
      }
      const nowMs = Date.now()
      if (nowMs - this.lastUpdate >= 2000) {
        this.lastUpdate = nowMs
      }
    },

    applyLow(msg: any) {
      if (msg.name !== undefined && this.name !== msg.name) this.name = msg.name
      if (msg.ip !== undefined && this.ip !== msg.ip) this.ip = msg.ip
      if (msg.robot_type !== undefined && this.robotType !== msg.robot_type) this.robotType = msg.robot_type
      if (msg.mode !== undefined && this.mode !== msg.mode) this.mode = msg.mode
      if (msg.status !== undefined && this.status !== msg.status) this.status = msg.status
      if (msg.map_name !== undefined) {
        const nextMapName = String(msg.map_name || '')
        const prevMapName = this.mapName
        if (this.mapName !== nextMapName) this.mapName = nextMapName
        const mapChanged = Boolean(prevMapName && prevMapName !== nextMapName)
        const mapMismatch = Boolean(this.map.name && this.map.name !== nextMapName && lastMapRequestedName !== nextMapName)
        const inCooldown = Date.now() - lastMapFailedAt < MAP_RETRY_COOLDOWN_MS
        if (nextMapName && (mapChanged || mapMismatch) && !mapRefreshInFlight && !inCooldown) {
          void this.refreshMap(nextMapName)
        }
      }
      if ((msg.localization_mode === '2d' || msg.localization_mode === '3d') && this.localizationMode !== msg.localization_mode) {
        this.localizationMode = msg.localization_mode
      }
      if (msg.localization_state !== undefined) {
        const parsedLoc = parseLocalizationState(msg.localization_state)
        if (parsedLoc?.available) {
          lastLocSuccessAtRaw = parsedLoc.updatedAtMs > 0 ? parsedLoc.updatedAtMs : Date.now()
        } else if (lastLocSuccessAtRaw > 0 && this.lastLocStateSuccessAtMs !== lastLocSuccessAtRaw) {
          this.lastLocStateSuccessAtMs = lastLocSuccessAtRaw
        }
        if (!localizationStateEqual(this.localizationState, parsedLoc)) {
          this.localizationState = parsedLoc
          this.localizationStateReceivedAt = Date.now()
        }
      } else if (msg.type === 'low' || msg.alarm !== undefined) {
        if (lastLocSuccessAtRaw > 0 && this.lastLocStateSuccessAtMs !== lastLocSuccessAtRaw) {
          this.lastLocStateSuccessAtMs = lastLocSuccessAtRaw
        }
        if (this.localizationState !== null) {
          this.localizationState = null
          this.localizationStateReceivedAt = Date.now()
        }
      }
      if (msg.calibration && typeof msg.calibration === 'object') {
        this.calibration = msg.calibration as VehicleCalibrationSnapshot
      }
      if (msg.score !== undefined && this.score !== msg.score) this.score = msg.score
      if (msg.battery !== undefined && this.battery !== msg.battery) this.battery = msg.battery
      if (msg.charing !== undefined) {
        const ch = !!msg.charing
        if (this.charging !== ch) this.charging = ch
      }
      if (msg.ctrl_mode !== undefined && this.ctrlMode !== msg.ctrl_mode) this.ctrlMode = msg.ctrl_mode
      if (msg.safe !== undefined) {
        const sf = !!msg.safe
        if (this.safe !== sf) this.safe = sf
      }
      if (msg.motor !== undefined) {
        const mt = !!msg.motor
        if (this.motor !== mt) this.motor = mt
      }
      if (msg.alarm !== undefined && this.alarm !== msg.alarm) this.alarm = msg.alarm
      if (msg.truck_state !== undefined) {
        const raw = typeof msg.truck_state === 'string' ? msg.truck_state : ''
        const nextTs = (VALID_TRUCK_STATES.has(raw as TruckState) ? raw : '') as TruckState
        if (this.truckState !== nextTs) this.truckState = nextTs
      } else if (msg.type === 'low' || msg.alarm !== undefined) {
        // 老版本车端全量低频帧/state 不带 truck_state 时显式清零，避免残留历史方向
        if (this.truckState !== '') this.truckState = ''
      }
      if (msg.faults !== undefined) {
        const parsed = parseVehicleFaults(msg.faults)
        if (parsed) {
          if (!faultsEqual(this.faults, parsed)) this.faults = parsed
          if (!this.faultsKnown) this.faultsKnown = true
        } else {
          if (this.faults.active.length || this.faults.taskError || this.faults.lastRouteResult) {
            this.faults = emptyVehicleFaults()
          }
          if (this.faultsKnown) this.faultsKnown = false
        }
      } else if (msg.type === 'low' || msg.alarm !== undefined) {
        // 老版本车端不带 faults 时清零，避免残留历史故障
        if (this.faults.active.length || this.faults.taskError || this.faults.lastRouteResult) {
          this.faults = emptyVehicleFaults()
        }
        if (this.faultsKnown) this.faultsKnown = false
      }
      if (msg.driver_status !== undefined) {
        const parsedDs = parseDriverStatus(msg.driver_status)
        if (
          Boolean(this.driverStatus) !== Boolean(parsedDs) ||
          (this.driverStatus &&
            parsedDs &&
            (this.driverStatus.systemStatus !== parsedDs.systemStatus ||
              this.driverStatus.systemErrorCode !== parsedDs.systemErrorCode))
        ) {
          this.driverStatus = parsedDs
        }
      } else if (msg.type === 'low' || msg.alarm !== undefined) {
        if (this.driverStatus !== null) this.driverStatus = null
      }
      if (msg.current_routes !== undefined) {
        if (!shallowObjEqual(this.currentRoutes, msg.current_routes)) {
          this.currentRoutes = msg.current_routes
        }
        const rk = typeof msg.current_routes?.routes === 'string'
        if (this.routesKnown !== rk) this.routesKnown = rk
      }
      if (msg.fork_info !== undefined && !shallowObjEqual(this.forkInfo, msg.fork_info)) {
        this.forkInfo = msg.fork_info
      }
      if (msg.input || msg.output || msg.virtual) {
        const nextIn = msg.input || this.io.input
        const nextOut = msg.output || this.io.output
        const nextVirt = msg.virtual || this.io.virtual
        if (!numArrEqual(this.io.input, nextIn) || !numArrEqual(this.io.output, nextOut) || !numArrEqual(this.io.virtual, nextVirt)) {
          this.io = markRaw({
            input: nextIn,
            output: nextOut,
            virtual: nextVirt
          })
        }
      }
    },

    applyMessage(msg: any) {
      if (!msg) return
      if (msg.type === 'high') this.applyHigh(msg)
      else if (msg.type === 'low') this.applyLow(msg)
      else {
        this.applyHigh(msg)
        this.applyLow(msg)
      }
    },

    acquireLaser() {
      laserConsumers += 1
      if (laserConsumers === 1) {
        lastLaserParseAt = 0
        wsClient?.setLaser(true, desiredLaserIntervalMs())
      }
    },

    releaseLaser() {
      if (laserConsumers > 0) laserConsumers -= 1
      if (laserConsumers === 0) {
        wsClient?.setLaser(false)
        if (this.laserGroups.length) this.laserGroups = markRaw([])
        if (this.laserNames.length) this.laserNames = []
      }
    },

    connectWs() {
      if (wsClient) return
      wsClient = new RobotWs(
        (msg) => this.applyMessage(msg),
        (connected) => {
          const becameOnline = connected && !this.connected
          this.connected = connected
          if (becameOnline) {
            // 车载屏在 jarvis-g 未启动前先进入后，jarvis-g 上线瞬间自动补拉地图、参数与全量状态
            void this.loadInitial()
          }
        },
        config.wsBase,
        laserConsumers > 0,
        desiredLaserIntervalMs()
      )
      wsClient.connect()
    },

    recordLocalizationState(snap: LocalizationStateSnapshot | null) {
      if (snap?.available) {
        lastLocSuccessAtRaw = snap.updatedAtMs > 0 ? snap.updatedAtMs : Date.now()
      } else if (lastLocSuccessAtRaw > 0 && this.lastLocStateSuccessAtMs !== lastLocSuccessAtRaw) {
        this.lastLocStateSuccessAtMs = lastLocSuccessAtRaw
      }
      if (!localizationStateEqual(this.localizationState, snap)) {
        this.localizationState = snap
        this.localizationStateReceivedAt = Date.now()
      }
    },

    disconnectWs() {
      if (wsClient) {
        wsClient.close()
        wsClient = null
      }
      this.connected = false
      this.poseKnown = false
      this.localizationMode = ''
      this.steerAngle = null
      this.wheelSpeed = null
      this.truckState = ''
      this.localizationState = null
      this.localizationStateReceivedAt = 0
      lastLocSuccessAtRaw = 0
      this.lastLocStateSuccessAtMs = 0
      this.faults = emptyVehicleFaults()
      this.driverStatus = null
      this.faultsKnown = false
      this.palletDetect = null
      this.palletDismissedKey = ''
    },

    dismissPalletOverlay() {
      if (this.palletDetect) {
        this.palletDismissedKey = `${this.palletDetect.version}:${this.palletDetect.updatedMs}`
      }
    },

    bumpMapList() {
      this.mapListVersion += 1
    },

    async refreshPointProfiles() {
      const seq = ++pointProfilesSeq
      try {
        const res = await getActiveMapPointProfiles()
        if (seq !== pointProfilesSeq) return
        const pts = res?.points && typeof res.points === 'object' ? markRaw({ ...res.points }) : markRaw({})
        this.pointProfiles = pts
        this.pointProfilesMapName = String(res?.mapName || '')
        this.pointProfilesVersion += 1
      } catch {
        // 离线或接口暂不可用时保留现有缓存，避免闪烁清空
      }
    },

    async refreshMap(expectedName?: string) {
      // 防止高频 /ws/low 或重复事件并发拉取多份大地图 JSON（28万~108万点）撑爆浏览器内存
      if (mapRefreshInFlight && expectedName && expectedName === lastMapRequestedName) {
        return mapRefreshInFlight
      }
      const seq = ++mapRefreshSeq
      lastMapRequestedName = expectedName || this.mapName || ''
      const job = (async () => {
        try {
          const fresh = await getMap()
          if (seq !== mapRefreshSeq) return
          const resolvedName = String(fresh?.name || expectedName || this.mapName || '')
          const rawData = fresh?.data && typeof fresh.data === 'object' ? markRaw(fresh.data) : null
          // 必须用 markRaw 禁止 Vue 3 深度代理海量 ObsPoints 点云数组，避免 GB 级内存泄漏
          this.map = markRaw({ name: resolvedName, data: rawData })
          if (resolvedName) {
            this.mapName = resolvedName
            lastMapRequestedName = resolvedName
          }
          lastMapFailedAt = 0
          this.mapVersion += 1
          void this.refreshPointProfiles()
        } catch {
          lastMapFailedAt = Date.now()
          // 车端离线或取图失败时不覆写 robot.mapName，避免名实分裂
        }
      })()
      mapRefreshInFlight = job
      try {
        await job
      } finally {
        if (mapRefreshInFlight === job) mapRefreshInFlight = null
      }
    },

    async loadInitial() {
      if (loadInitialInFlight) return loadInitialInFlight
      const job = (async () => {
        try {
          const state = await getState()
          this.applyMessage(state)
        } catch {
          /* ignore */
        }
        // 已有同名地图数据时跳过重复全量拉取，避免重连时反复反序列化大地图 JSON
        if (!this.map.data || (this.mapName && this.map.name !== this.mapName)) {
          await this.refreshMap(this.mapName || undefined)
        } else {
          void this.refreshPointProfiles()
        }
        try {
          const params = await getParamsInfo()
          this.paramsInfo = params && typeof params === 'object' ? markRaw(params) : markRaw({})
        } catch {
          /* ignore */
        }
      })()
      loadInitialInFlight = job
      try {
        await job
      } finally {
        if (loadInitialInFlight === job) loadInitialInFlight = null
      }
    }
  }
})
