export interface VehicleFaultItem {
  code: string
  source: string
  level: number
  detail: string
  ts: string
}

export interface VehicleTaskError {
  seq: number
  code: string
  detail: string
  ts: string
  level: number
}

export interface VehicleRouteResult {
  seq: number
  routes: string
  state: string
  mode: string
  ts: string
}

export interface VehicleFaults {
  active: VehicleFaultItem[]
  taskError: VehicleTaskError | null
  lastRouteResult: VehicleRouteResult | null
}

export interface DriverStatus {
  systemStatus: string
  systemErrorCode: number
}

export interface DirectDriverSnapshot {
  connected: boolean
  source: string
  systemStatus: string
  systemErrorCode: number
  battery: number | null
  faultSystem: number
  faultDriver: number
  activeFaults: VehicleFaultItem[]
  ts: number
}

export interface FlowFailure {
  code: string
  title: string
  category: string
  severity: 'fatal' | 'error' | 'warn' | string
  detail: string
  suggestion: string
  source: string
  ts?: string
  flowId?: string
  flowName?: string
  nodeId?: string | null
  nodeLabel?: string
  occurredAt?: number
}

export interface FaultCatalogEntry {
  title: string
  category: string
  severity: 'fatal' | 'error' | 'warn' | string
  suggestion: string
  screenText?: string
}

export interface ResolvedFault {
  code: string
  title: string
  category: string
  severity: 'fatal' | 'error' | 'warn'
  detail: string
  suggestion: string
  source: string
  ts: string
  level: number
}

const FALLBACK_CATALOG: Record<string, FaultCatalogEntry> = {
  ERROR0500: { title: '里程计数据超时', category: '传感器', severity: 'fatal', suggestion: '检查工控机与底层控制器连接，必要时重启车辆' },
  ERROR0502: { title: '主激光数据超时', category: '传感器', severity: 'fatal', suggestion: '检查主激光网线、供电与指示灯状态' },
  ERROR0503: { title: '左侧激光数据超时', category: '传感器', severity: 'error', suggestion: '检查左侧避障激光线路与供电状态' },
  ERROR0504: { title: '右侧激光数据超时', category: '传感器', severity: 'error', suggestion: '检查右侧避障激光线路与供电状态' },
  ERROR0505: { title: '尾叉激光数据超时', category: '传感器', severity: 'error', suggestion: '检查尾叉激光线路与供电状态' },
  ERROR0506: { title: '顶部深度相机数据超时', category: '传感器', severity: 'error', suggestion: '检查顶部深度相机线路与供电状态' },
  ERROR0507: { title: '底部深度相机数据超时', category: '传感器', severity: 'error', suggestion: '检查底部深度相机线路与供电状态' },
  ERROR0508: { title: '定位丢失', category: '定位导航', severity: 'fatal', suggestion: '核对地图后在后台执行重定位' },
  ERROR0509: { title: '充电异常', category: '充电', severity: 'error', suggestion: '检查充电对接与充电桩通信状态' },
  ERROR0511: { title: '激光启动初始化失败', category: '传感器', severity: 'fatal', suggestion: '检查对应激光雷达接线、IP 与电源后重启服务' },
  ERROR0702: { title: '托盘检测异常，未检测到托盘', category: '栈板取放', severity: 'error', suggestion: '检查托盘尺寸配置及深度相机状态' },
  ERROR0703: { title: '货物检测异常，未成功叉取货物', category: '栈板取放', severity: 'error', suggestion: '检查装货是否压实双侧挡板' },
  ERROR0704: { title: '挡板状态异常，货物可能脱落', category: '栈板取放', severity: 'fatal', suggestion: '立即检查货物与挡板状态是否匹配' },
  ERROR0900: { title: '车辆周围检测到障碍物', category: '安全避障', severity: 'warn', suggestion: '移开周围障碍物后将自动恢复' },
  ERROR1000: { title: '货叉动作超时', category: '货叉', severity: 'error', suggestion: '检查货叉升降/伸缩机构及限位状态' },
  ERROR1005: { title: '路径不可达', category: '路径规划', severity: 'error', suggestion: '检查任务路径点连通性与地图配置' },
  ERROR1006: { title: '硬急停触发导致货叉任务中断', category: '安全急停', severity: 'fatal', suggestion: '确认现场安全后解除急停并按复位键' },
  ERROR1012: { title: '车辆初始位置不在路径上', category: '路径规划', severity: 'error', suggestion: '手动将车辆开到起点附近后重试' },
  ERROR1016: { title: '相机无法识别到栈板', category: '栈板取放', severity: 'error', suggestion: '确认栈板在视场内且偏角小于 20° 后重试' },
  ERROR1017: { title: '货叉已抬升但挡板未触发', category: '栈板取放', severity: 'error', suggestion: '检查挡板是否压实或空载前是否已降叉' },
  ERROR1018: { title: '取货时仅单侧挡板触发', category: '栈板取放', severity: 'error', suggestion: '检查双侧挡板是否均被压实' },
  ERROR1019: { title: '取货时双侧挡板均未触发', category: '栈板取放', severity: 'error', suggestion: '检查库位是否有货与挡板开关状态' },
  ERROR1021: { title: '车上已有货物，无法重复取货', category: '栈板取放', severity: 'error', suggestion: '确认车上是否已有货物或挡板误触发' },
  ERROR1029: { title: '起步检查失败：插齿高位但无货', category: '货叉', severity: 'error', suggestion: '空载移动前请先降下货叉至低位' },
  FORKAI_MANUAL_MODE: {
    title: '车辆处于手动模式，无法执行自动任务',
    category: '手自动模式',
    severity: 'warn',
    suggestion: '请将车身手自动开关切回自动模式后，再重新下发任务'
  }
}

const SEVERITY_RANK: Record<string, number> = { fatal: 0, error: 1, warn: 2 }

export function emptyVehicleFaults(): VehicleFaults {
  return { active: [], taskError: null, lastRouteResult: null }
}

export function formatDriverErrorHex(code: number): string {
  const n = Number.isFinite(code) && code > 0 ? Math.floor(code) : 0
  return `0x${n.toString(16).toUpperCase().padStart(4, '0')}`
}

export function parseDriverStatus(raw: unknown): DriverStatus | null {
  if (!raw || typeof raw !== 'object') return null
  const obj = raw as Record<string, any>
  if (obj.system_status === undefined && obj.system_error_code === undefined) return null
  const code = Number(obj.system_error_code)
  return {
    systemStatus: typeof obj.system_status === 'string' ? obj.system_status.trim() : '',
    systemErrorCode: Number.isFinite(code) && code > 0 ? Math.floor(code) : 0
  }
}

export function parseDirectDriver(raw: unknown): DirectDriverSnapshot | null {
  if (!raw || typeof raw !== 'object') return null
  const obj = raw as Record<string, any>
  const connected = Boolean(obj.connected)
  const errCodeRaw = Number(obj.system_error_code)
  const fSysRaw = Number(obj.fault_system)
  const fDrvRaw = Number(obj.fault_driver)
  const batRaw = obj.battery
  let battery: number | null = null
  if (typeof batRaw === 'number' && Number.isFinite(batRaw) && batRaw >= 0 && batRaw <= 100) {
    battery = Math.round(batRaw)
  }
  const activeFaults: VehicleFaultItem[] = Array.isArray(obj.active_faults)
    ? obj.active_faults
        .filter((x: any) => x && typeof x === 'object' && typeof x.code === 'string' && x.code.trim())
        .map((x: any) => ({
          code: String(x.code).trim(),
          source: typeof x.source === 'string' && x.source ? x.source : 'driver',
          level: Number(x.level) || 2,
          detail: typeof x.detail === 'string' ? x.detail.trim() : '',
          ts: typeof x.ts === 'string' ? x.ts.trim() : ''
        }))
    : []
  return {
    connected,
    source: typeof obj.source === 'string' && obj.source ? obj.source : 'ros_direct',
    systemStatus: typeof obj.system_status === 'string' ? obj.system_status.trim() : '',
    systemErrorCode: Number.isFinite(errCodeRaw) && errCodeRaw > 0 ? Math.floor(errCodeRaw) : 0,
    battery,
    faultSystem: Number.isFinite(fSysRaw) && fSysRaw > 0 ? Math.floor(fSysRaw) : 0,
    faultDriver: Number.isFinite(fDrvRaw) && fDrvRaw > 0 ? Math.floor(fDrvRaw) : 0,
    activeFaults: connected ? activeFaults : [],
    ts: Number(obj.ts) || 0
  }
}

export function parseVehicleFaults(raw: unknown): VehicleFaults | null {
  if (!raw || typeof raw !== 'object') return null
  const obj = raw as Record<string, any>
  const active: VehicleFaultItem[] = Array.isArray(obj.active)
    ? obj.active
        .filter((x: any) => x && typeof x === 'object' && typeof x.code === 'string' && x.code.trim())
        .map((x: any) => ({
          code: String(x.code).trim(),
          source: typeof x.source === 'string' && x.source ? x.source : 'runtime',
          level: Number(x.level) || 1,
          detail: typeof x.detail === 'string' ? x.detail.trim() : '',
          ts: typeof x.ts === 'string' ? x.ts.trim() : ''
        }))
    : []

  let taskError: VehicleTaskError | null = null
  if (obj.task_error && typeof obj.task_error === 'object' && typeof obj.task_error.code === 'string' && obj.task_error.code.trim()) {
    taskError = {
      seq: Number(obj.task_error.seq) || 0,
      code: String(obj.task_error.code).trim(),
      detail: typeof obj.task_error.detail === 'string' ? obj.task_error.detail.trim() : '',
      ts: typeof obj.task_error.ts === 'string' ? obj.task_error.ts.trim() : '',
      level: Number(obj.task_error.level) || 2
    }
  }

  let lastRouteResult: VehicleRouteResult | null = null
  if (
    obj.last_route_result &&
    typeof obj.last_route_result === 'object' &&
    typeof obj.last_route_result.routes === 'string' &&
    obj.last_route_result.routes
  ) {
    lastRouteResult = {
      seq: Number(obj.last_route_result.seq) || 0,
      routes: String(obj.last_route_result.routes),
      state: String(obj.last_route_result.state || ''),
      mode: String(obj.last_route_result.mode || ''),
      ts: String(obj.last_route_result.ts || '')
    }
  }

  return { active, taskError, lastRouteResult }
}

function lookupEntry(code: string, catalog?: Record<string, FaultCatalogEntry>): FaultCatalogEntry | undefined {
  const norm = code.trim()
  const base = norm.includes('-') ? norm.slice(0, norm.lastIndexOf('-')) : norm
  return catalog?.[norm] || catalog?.[base] || FALLBACK_CATALOG[norm] || FALLBACK_CATALOG[base]
}

function normSeverity(raw?: string, level?: number): 'fatal' | 'error' | 'warn' {
  if (raw === 'fatal' || raw === 'error' || raw === 'warn') return raw
  return (level || 1) >= 2 ? 'fatal' : 'error'
}

export function resolveVehicleFault(
  item: VehicleFaultItem,
  catalog?: Record<string, FaultCatalogEntry>
): ResolvedFault {
  const entry = lookupEntry(item.code, catalog)
  return {
    code: item.code,
    title: entry?.title || item.detail || `车端故障 ${item.code}`,
    category: entry?.category || (item.source === 'driver' ? '底层驱动' : item.source === 'ucore' ? '底层硬件' : '系统'),
    severity: normSeverity(entry?.severity, item.level),
    detail: item.detail,
    suggestion:
      entry?.suggestion ||
      (item.source === 'driver'
        ? '请记录底层错误码与状态信息，排查驱动器后复位，必要时联系售后支持'
        : '请记录错误码并检查车体与传感器状态，必要时联系售后支持'),
    source: item.source,
    ts: item.ts,
    level: item.level
  }
}

export function resolveTaskError(
  te: VehicleTaskError,
  catalog?: Record<string, FaultCatalogEntry>
): ResolvedFault {
  const entry = lookupEntry(te.code, catalog)
  return {
    code: te.code,
    title: entry?.title || te.detail || `任务报错 ${te.code}`,
    category: entry?.category || '任务执行',
    severity: normSeverity(entry?.severity, te.level),
    detail: te.detail,
    suggestion: entry?.suggestion || '请按现场排查后按车身复位键重新下发任务',
    source: 'task',
    ts: te.ts,
    level: te.level
  }
}

export function sortResolvedFaults(list: ResolvedFault[]): ResolvedFault[] {
  return [...list].sort((a, b) => {
    const aObs = a.code === 'ERROR0900' ? 1 : 0
    const bObs = b.code === 'ERROR0900' ? 1 : 0
    if (aObs !== bObs) return aObs - bObs
    const sa = SEVERITY_RANK[a.severity] ?? 2
    const sb = SEVERITY_RANK[b.severity] ?? 2
    if (sa !== sb) return sa - sb
    return a.code.localeCompare(b.code)
  })
}

export function sourceLabel(source?: string): string {
  switch (source) {
    case 'runtime':
      return '车端运行'
    case 'init':
      return '启动自检'
    case 'ucore':
      return '底层硬件'
    case 'driver':
      return '底层驱动'
    case 'task':
      return '车端任务'
    case 'forkai':
      return '任务引擎'
    case 'laser':
    case 'laser1':
    case 'laser2':
    case 'laser_back':
      return '激光雷达'
    default:
      return source || '系统'
  }
}

export function severityLabel(severity?: string): string {
  if (severity === 'fatal') return '严重'
  if (severity === 'warn') return '提示'
  return '故障'
}

export function formatFaultTime(ts?: string | number): string {
  if (typeof ts === 'number' && Number.isFinite(ts) && ts > 0) {
    const d = new Date(ts)
    const p = (n: number) => String(n).padStart(2, '0')
    return `${d.getMonth() + 1}/${d.getDate()} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
  }
  if (typeof ts === 'string' && ts.trim()) {
    // 兼容 "2026-07-06-14-21-10" 或 "2026-07-06 14:21:10"
    const s = ts.trim()
    const m = s.match(/^(\d{4})-(\d{2})-(\d{2})[- ](\d{2})[-:](\d{2})[-:](\d{2})$/)
    if (m) return `${Number(m[2])}/${Number(m[3])} ${m[4]}:${m[5]}:${m[6]}`
    return s
  }
  return ''
}
