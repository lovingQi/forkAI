import { markRaw } from 'vue'
import { defineStore } from 'pinia'
import { RobotWs } from '@/api/ws'
import { getState, getMap, getParamsInfo } from '@/api/http'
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

export type { DirectDriverSnapshot, DriverStatus, TruckState, VehicleFaults }

export interface Point {
  x: number
  y: number
}

export interface LaserGroup {
  name: string
  points: Point[]
}

export interface RobotSize {
  width: number
  length: number
  length_front: number
  length_rear: number
}

function parseTriple(s?: string): [number, number, number] {
  if (!s) return [0, 0, 0]
  const parts = s.split(',').map((v) => parseFloat(v))
  return [parts[0] || 0, parts[1] || 0, parts[2] || 0]
}

function parsePointsString(s?: string): Point[] {
  if (!s) return []
  const nums = s.trim().split(/\s+/).map((v) => parseFloat(v))
  const pts: Point[] = []
  for (let i = 0; i + 1 < nums.length; i += 2) {
    pts.push({ x: nums[i], y: nums[i + 1] })
  }
  return pts
}

let wsClient: RobotWs | null = null
let mapRefreshSeq = 0
let laserConsumers = 0
let lastLaserParseAt = 0
const LASER_MIN_INTERVAL_MS = 200

function tripleChanged(a: [number, number, number], b: [number, number, number]): boolean {
  return a[0] !== b[0] || a[1] !== b[1] || a[2] !== b[2]
}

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
    laserGroups: [] as LaserGroup[],
    pathPoints: [] as Point[],
    routePlan: { status: 'idle', version: 0, points: [] as Point[] },
    clearances: [] as Point[],
    robotSize: { width: 0, length: 0, length_front: 0, length_rear: 0 } as RobotSize,
    map: { name: '', data: null as any },
    paramsInfo: {} as Record<string, Record<string, any>>,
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
    }
  },

  actions: {
    applyDirectDriver(raw: unknown) {
      const parsed = parseDirectDriver(raw)
      if (parsed) {
        this.directDriver = parsed
      }
    },
    applyHigh(msg: any) {
      if (msg.vel) {
        const nextVel = parseTriple(msg.vel)
        if (tripleChanged(this.vel, nextVel)) this.vel = nextVel
      }
      if (typeof msg.steer_angle === 'number' && Number.isFinite(msg.steer_angle)) {
        if (this.steerAngle !== msg.steer_angle) this.steerAngle = msg.steer_angle
      } else if (msg.type === 'high') {
        if (this.steerAngle !== null) this.steerAngle = null
      }
      if (typeof msg.wheel_speed === 'number' && Number.isFinite(msg.wheel_speed)) {
        if (this.wheelSpeed !== msg.wheel_speed) this.wheelSpeed = msg.wheel_speed
      } else if (msg.type === 'high') {
        if (this.wheelSpeed !== null) this.wheelSpeed = null
      }
      if (msg.pose) {
        const nextPose = parseTriple(msg.pose)
        if (tripleChanged(this.pose, nextPose)) this.pose = nextPose
      }
      if (laserConsumers > 0 && msg.laser_data && Array.isArray(msg.laser_data.data)) {
        const now = performance.now()
        if (now - lastLaserParseAt >= LASER_MIN_INTERVAL_MS) {
          lastLaserParseAt = now
          this.laserGroups = markRaw(
            msg.laser_data.data.map((g: any) => ({
              name: typeof g?.name === 'string' ? g.name.trim() : '',
              points: parsePointsString(g?.points)
            }))
          )
        }
      }
      if (msg.path_points && Array.isArray(msg.path_points.points)) {
        this.pathPoints = markRaw(msg.path_points.points.map((p: any) => ({ x: p.x, y: p.y })))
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
      if (msg.clearances && Array.isArray(msg.clearances.points)) {
        const rawClr = msg.clearances.points
        if (rawClr.length || this.clearances.length) {
          this.clearances = markRaw(rawClr.map((p: any) => ({ x: p.x, y: p.y })))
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
      if (nowMs - this.lastUpdate >= 1000) {
        this.lastUpdate = nowMs
      }
    },

    applyLow(msg: any) {
      if (msg.name !== undefined) this.name = msg.name
      if (msg.ip !== undefined) this.ip = msg.ip
      if (msg.robot_type !== undefined) this.robotType = msg.robot_type
      if (msg.mode !== undefined) this.mode = msg.mode
      if (msg.status !== undefined) this.status = msg.status
      if (msg.map_name !== undefined) {
        const nextMapName = String(msg.map_name || '')
        const prevMapName = this.mapName
        this.mapName = nextMapName
        if (nextMapName && ((prevMapName && prevMapName !== nextMapName) || (this.map.name && this.map.name !== nextMapName))) {
          void this.refreshMap(nextMapName)
        }
      }
      if (msg.localization_mode === '2d' || msg.localization_mode === '3d') {
        this.localizationMode = msg.localization_mode
      }
      if (msg.score !== undefined) this.score = msg.score
      if (msg.battery !== undefined) this.battery = msg.battery
      if (msg.charing !== undefined) this.charging = !!msg.charing
      if (msg.ctrl_mode !== undefined) this.ctrlMode = msg.ctrl_mode
      if (msg.safe !== undefined) this.safe = !!msg.safe
      if (msg.motor !== undefined) this.motor = !!msg.motor
      if (msg.alarm !== undefined) this.alarm = msg.alarm
      if (msg.truck_state !== undefined) {
        const raw = typeof msg.truck_state === 'string' ? msg.truck_state : ''
        this.truckState = (VALID_TRUCK_STATES.has(raw as TruckState) ? raw : '') as TruckState
      } else if (msg.type === 'low' || msg.alarm !== undefined) {
        // 老版本车端全量低频帧/state 不带 truck_state 时显式清零，避免残留历史方向
        this.truckState = ''
      }
      if (msg.faults !== undefined) {
        const parsed = parseVehicleFaults(msg.faults)
        if (parsed) {
          this.faults = parsed
          this.faultsKnown = true
        } else {
          this.faults = emptyVehicleFaults()
          this.faultsKnown = false
        }
      } else if (msg.type === 'low' || msg.alarm !== undefined) {
        // 老版本车端不带 faults 时清零，避免残留历史故障
        this.faults = emptyVehicleFaults()
        this.faultsKnown = false
      }
      if (msg.driver_status !== undefined) {
        this.driverStatus = parseDriverStatus(msg.driver_status)
      } else if (msg.type === 'low' || msg.alarm !== undefined) {
        this.driverStatus = null
      }
      if (msg.type === 'low' || msg.alarm !== undefined) {
        this.lastLowUpdate = Date.now()
      }
      if (msg.current_routes !== undefined) {
        this.currentRoutes = msg.current_routes
        const routes = msg.current_routes?.routes
        this.routesKnown = typeof routes === 'string'
      }
      if (msg.fork_info !== undefined) this.forkInfo = msg.fork_info
      if (msg.input || msg.output || msg.virtual) {
        this.io = {
          input: msg.input || this.io.input,
          output: msg.output || this.io.output,
          virtual: msg.virtual || this.io.virtual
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
        wsClient?.setLaser(true)
      }
    },

    releaseLaser() {
      if (laserConsumers > 0) laserConsumers -= 1
      if (laserConsumers === 0) {
        wsClient?.setLaser(false)
        if (this.laserGroups.length) this.laserGroups = markRaw([])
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
            // 车载屏/后台在 jarvis-g 未启动前先进入后，jarvis-g 上线瞬间自动补拉地图、参数与全量状态
            void this.loadInitial()
          }
        },
        config.wsBase,
        laserConsumers > 0
      )
      wsClient.connect()
    },

    disconnectWs() {
      if (wsClient) {
        wsClient.close()
        wsClient = null
      }
      this.connected = false
      this.steerAngle = null
      this.wheelSpeed = null
      this.truckState = ''
      this.faults = emptyVehicleFaults()
      this.driverStatus = null
      this.faultsKnown = false
    },

    bumpMapList() {
      this.mapListVersion += 1
    },

    async refreshMap(expectedName?: string) {
      const seq = ++mapRefreshSeq
      try {
        const fresh = await getMap()
        if (seq !== mapRefreshSeq) return
        this.map = fresh
        if (fresh?.name) this.mapName = fresh.name
        else if (expectedName) this.mapName = expectedName
        this.mapVersion += 1
      } catch {
        // 车端离线或取图失败时不覆写 robot.mapName，避免名实分裂
      }
    },

    async loadInitial() {
      try {
        const state = await getState()
        this.applyMessage(state)
      } catch {
        /* ignore */
      }
      await this.refreshMap()
      try {
        this.paramsInfo = await getParamsInfo()
      } catch {
        /* ignore */
      }
    }
  }
})
