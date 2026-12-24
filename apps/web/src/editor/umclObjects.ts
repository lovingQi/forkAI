import {
  AREA_SCHEMAS,
  extractAreaParamsFromSource,
  parseVelLimitFromName
} from './areaSchemas'

export type Pt = { x: number; y: number }

export type Conn = {
  name: string
  cost?: number
  posture?: string
  type?: number
  x1?: number
  y1?: number
  x2?: number
  y2?: number
  extra?: Record<string, unknown>
}

export type SemKind =
  | 'feature-line'
  | 'reflector'
  | 'pole'
  | 'qr-code'
  | 'zone'
  | 'dock'
  | 'charge'
  | 'goal'
  | 'path'
  | 'safety-area'
  | 'raw'

export type Sem = {
  uid: string
  group: string
  name: string
  kind: SemKind
  start?: Pt
  end?: Pt
  position?: Pt
  yaw?: number
  min?: Pt
  max?: Pt
  polygon?: Pt[]
  vel?: number
  areaParams?: Record<string, number | boolean | string>
  modified?: boolean
  transformed?: boolean
  allowPassingThrough?: boolean
  liftWarehouse?: boolean
  connections?: Conn[]
  readonly?: boolean
  source: Record<string, unknown>
}

export const ZONE_GROUPS = [
  'ReflectorSector',
  'LandmarkLocalizationSector',
  'LineSector',
  'QrcodeSector',
  'RelocationSector',
  'LaserIgnoreZone',
  'StableSector',
  'LocalizationMapExcludeZone'
] as const

export const EDITABLE_SAFETY_AREA_GROUPS = [
  'ForbiddenArea',
  'ForbiddenLine',
  'AvoidFixArea',
  'LaserShrinkArea',
  'IOSheildArea',
  'OutPalletArea',
  'VelLimitArea',
  'AvoidArea',
  'DetourArea',
  'DevComArea',
  'NoTaskArea',
  'Door',
  'IOArea',
  'FrozenIOArea',
  'VIOArea',
  'TurntableArea'
] as const

export const SAFETY_AREA_GROUPS = [
  'AvoidArea',
  'AvoidFixArea',
  'ForbiddenArea',
  'ForbiddenLine',
  'LaserShrinkArea',
  'IOSheildArea',
  'OutPalletArea',
  'DevComArea',
  'VelLimitArea',
  'NoIOArea',
  'NoSonarArea',
  'NoReplanArea',
  'NoLostArea',
  'NoLostSector',
  'TurntableArea',
  'NoTaskArea',
  'LocateFixArea',
  'NoRotateExitArea',
  'DetourArea',
  'VIOArea',
  'FrozenIOArea',
  'IOArea',
  'Door'
] as const

export const FEATURE_GROUPS = ['FeatureLine', 'Reflector', 'Pole', 'QrCode'] as const

export const PLACE_GROUPS = ['PathPoint', 'GoalWithHeading', 'Dock', 'ChargingPoint'] as const

const POINT_GROUPS = new Set(['Reflector', 'Pole', 'QrCode', 'Dock', 'ChargingPoint', 'GoalWithHeading', 'PathPoint'])
const ZONE_SET = new Set<string>(ZONE_GROUPS)
const SAFETY_AREA_SET = new Set<string>(SAFETY_AREA_GROUPS)
const EDITABLE_SAFETY_AREA_SET = new Set<string>(EDITABLE_SAFETY_AREA_GROUPS)

export function resolutionMm(mapRes: number): number {
  return mapRes < 1 ? mapRes * 1000 : mapRes
}

export function isSafetyAreaGroup(group: string): boolean {
  return SAFETY_AREA_SET.has(group)
}

export function isEditableSafetyAreaGroup(group: string): boolean {
  return EDITABLE_SAFETY_AREA_SET.has(group)
}

export function isZoneGroup(group: string): boolean {
  return ZONE_SET.has(group)
}

export function isLineGroup(group: string): boolean {
  return group === 'FeatureLine' || group === 'ForbiddenLine'
}

export function isPolygonCapableGroup(group: string): boolean {
  return EDITABLE_SAFETY_AREA_SET.has(group) && group !== 'ForbiddenLine'
}

export function groupLabel(group: string): string {
  const labels: Record<string, string> = {
    FeatureLine: '特征线',
    Reflector: '反光柱',
    Pole: '立柱',
    QrCode: '二维码',
    Dock: '充电桩',
    ChargingPoint: '充电点',
    GoalWithHeading: '目标点',
    PathPoint: '路径点',
    ReflectorSector: '反光柱区域',
    LandmarkLocalizationSector: '地标定位区域',
    LineSector: '线区域',
    QrcodeSector: '二维码区域',
    RelocationSector: '重定位区域',
    LaserIgnoreZone: '激光忽略区域',
    StableSector: '稳定区域',
    LocalizationMapExcludeZone: '定位排除区域',
    AvoidArea: '避障区',
    AvoidFixArea: '避障修正区',
    ForbiddenArea: '禁行区',
    ForbiddenLine: '禁行线',
    LaserShrinkArea: '雷达收缩区',
    IOSheildArea: 'IO屏蔽区',
    OutPalletArea: '出货区',
    DevComArea: '设备通信区',
    VelLimitArea: '限速区',
    NoIOArea: '免IO区',
    NoSonarArea: '免超声区',
    NoReplanArea: '禁重规划区',
    NoLostArea: '防丢定位区',
    NoLostSector: '防丢扇区',
    TurntableArea: '转盘区',
    NoTaskArea: '禁任务区',
    LocateFixArea: '定位修正区',
    NoRotateExitArea: '禁旋转退出区',
    DetourArea: '绕行区',
    VIOArea: '虚拟IO区',
    FrozenIOArea: '冻结IO区',
    IOArea: 'IO区',
    Door: '自动门区'
  }
  return labels[group] || group
}

let uidSeq = 1

export function parseUmcl(map: Record<string, any>): { points: Pt[]; objects: Sem[] } {
  const points: Pt[] = []
  for (const column of map.ObsPoints || []) {
    if (!Array.isArray(column) || column.length < 2) continue
    const x = Number(column[0])
    if (!Number.isFinite(x)) continue
    for (let index = 1; index < column.length; index += 1) {
      const y = Number(column[index])
      if (Number.isFinite(y)) points.push({ x, y })
    }
  }
  const objects: Sem[] = []
  const objs = map.Objs
  if (objs && typeof objs === 'object' && !Array.isArray(objs)) {
    for (const [group, entries] of Object.entries(objs)) {
      if (!Array.isArray(entries)) continue
      for (const entry of entries) {
        const parsed = parseEntry(group, entry)
        if (parsed) objects.push(parsed)
      }
    }
  }
  return { points, objects }
}

export function serializeUmcl(
  map: Record<string, any>,
  points: Pt[],
  objects: Sem[],
  resolution: number
): Record<string, any> {
  const columns = new Map<number, Set<number>>()
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity

  for (let i = 0; i < points.length; i += 1) {
    const pt = points[i]
    // 保留已有障碍点原始坐标（避免原点偏移导致重采样丢点）；新绘制点已在 raster 阶段按 resolution 对齐
    const sx = Math.round(pt.x)
    const sy = Math.round(pt.y)
    let bucket = columns.get(sx)
    if (!bucket) {
      bucket = new Set<number>()
      columns.set(sx, bucket)
    }
    bucket.add(sy)
    if (sx < minX) minX = sx
    if (sx > maxX) maxX = sx
    if (sy < minY) minY = sy
    if (sy > maxY) maxY = sy
  }

  const obs = [...columns.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([x, ys]) => [x, ...[...ys].sort((a, b) => a - b)])

  const used = obs.length ? obs : [[0, 0]]
  if (!obs.length) {
    minX = 0
    maxX = 0
    minY = 0
    maxY = 0
  }

  let totalPoints = 0
  for (let i = 0; i < used.length; i += 1) totalPoints += used[i].length - 1

  // 建立 PathPoint 坐标索引，用于同步 legacy vertex / costs / postures / bezier 字段
  const pathPoseByName = new Map<string, Pt>()
  for (const obj of objects) {
    if (obj.kind === 'path' && obj.name && obj.position) {
      pathPoseByName.set(obj.name, obj.position)
    }
  }

  const grouped: Record<string, Record<string, unknown>[]> = {}
  for (const object of objects) {
    grouped[object.group] = grouped[object.group] || []
    grouped[object.group].push(serializeObject(object, pathPoseByName))
  }

  return {
    ...map,
    ObsPoints: used,
    NumPoints: totalPoints,
    MinPose: `${minX} ${minY}`,
    MaxPose: `${maxX} ${maxY}`,
    Objs: grouped
  }
}

function parseEntry(group: string, entry: any): Sem | null {
  if (!entry || typeof entry !== 'object') return null
  const source = deepClonePlain(entry)
  const base = {
    uid: `obj-${uidSeq++}`,
    group,
    name: typeof entry.name === 'string' ? entry.name : '',
    source
  }

  if (group === 'FeatureLine') {
    const points = pointList(entry.points)
    if (points.length !== 2) return { ...base, kind: 'raw', readonly: true }
    return { ...base, kind: 'feature-line', start: points[0], end: points[1] }
  }

  if (ZONE_SET.has(group)) {
    const points = pointList(entry.points)
    if (points.length !== 2) return { ...base, kind: 'raw', readonly: true }
    return {
      ...base,
      kind: 'zone',
      min: { x: Math.min(points[0].x, points[1].x), y: Math.min(points[0].y, points[1].y) },
      max: { x: Math.max(points[0].x, points[1].x), y: Math.max(points[0].y, points[1].y) },
      yaw: poseYaw(entry.pose)
    }
  }

  // 车端安全/业务区域：有几何点位的全部开放查看与编辑（未修改时仍 100% 原样无损回写）
  if (SAFETY_AREA_SET.has(group)) {
    const pts = pointList(entry.points)
    const poseCenter = posePoint(entry.pose) || undefined
    const readonly = false
    const velNum = Number(entry.vel)
    const velFromName = group === 'VelLimitArea' ? parseVelLimitFromName(base.name) : undefined
    const velPart =
      group === 'VelLimitArea'
        ? Number.isFinite(velNum) && entry.vel !== undefined && entry.vel !== ''
          ? { vel: velNum }
          : velFromName !== undefined
            ? { vel: velFromName }
            : {}
        : {}
    const areaParams = extractAreaParamsFromSource(group, entry)
    const paramsPart = areaParams ? { areaParams } : {}
    if (group === 'ForbiddenLine' && pts.length === 2) {
      return {
        ...base,
        kind: 'safety-area',
        readonly,
        start: pts[0],
        end: pts[1],
        position: poseCenter,
        yaw: poseYaw(entry.pose),
        ...paramsPart
      }
    }
    if (pts.length >= 2) {
      let minX = Infinity
      let minY = Infinity
      let maxX = -Infinity
      let maxY = -Infinity
      for (const p of pts) {
        if (p.x < minX) minX = p.x
        if (p.x > maxX) maxX = p.x
        if (p.y < minY) minY = p.y
        if (p.y > maxY) maxY = p.y
      }
      return {
        ...base,
        kind: 'safety-area',
        readonly,
        min: { x: minX, y: minY },
        max: { x: maxX, y: maxY },
        ...(pts.length >= 3 ? { polygon: pts } : {}),
        position: poseCenter,
        yaw: poseYaw(entry.pose),
        ...velPart,
        ...paramsPart
      }
    }
    if (poseCenter) {
      return {
        ...base,
        kind: 'safety-area',
        readonly: true,
        position: poseCenter,
        yaw: poseYaw(entry.pose),
        ...velPart,
        ...paramsPart
      }
    }
    return { ...base, kind: 'raw', readonly: true }
  }

  // 任何未知对象组：原样保留，绝不改写为 reflector 坐标 (0,0)
  if (!POINT_GROUPS.has(group)) {
    return { ...base, kind: 'raw', readonly: true }
  }

  const position = posePoint(entry.pose)
  if (!position) return { ...base, kind: 'raw', readonly: true }

  const kind: SemKind =
    group === 'QrCode'
      ? 'qr-code'
      : group === 'GoalWithHeading'
        ? 'goal'
        : group === 'PathPoint'
          ? 'path'
          : group === 'Dock'
            ? 'dock'
            : group === 'ChargingPoint'
              ? 'charge'
              : group === 'Pole'
                ? 'pole'
                : 'reflector'

  return {
    ...base,
    kind,
    position,
    yaw: poseYaw(entry.pose),
    ...(typeof entry.allowPassingThrough === 'boolean'
      ? { allowPassingThrough: entry.allowPassingThrough }
      : {}),
    ...(typeof entry.LiftWarehouse === 'boolean' ? { liftWarehouse: entry.LiftWarehouse } : {}),
    ...(group === 'PathPoint' ? { connections: parseConnections(entry) } : {})
  }
}

function serializeObject(
  object: Sem,
  pathPoseByName: Map<string, Pt>
): Record<string, unknown> {
  // 未知对象组原样无损回写
  if (object.kind === 'raw') {
    return deepClonePlain(object.source)
  }

  // 车端安全区域：未发生编辑或整图变换时 100% 原样返回 source；编辑/变换后保留全部未知字段并同步几何与参数
  if (object.kind === 'safety-area') {
    const result = deepClonePlain(object.source)
    if (!object.transformed && !object.modified) {
      return result
    }
    if (object.modified) {
      result.name = object.name
      if (object.group === 'VelLimitArea' && object.vel !== undefined && Number.isFinite(object.vel)) {
        result.vel = Math.round(object.vel)
      }
      const schema = AREA_SCHEMAS[object.group]
      if (schema && schema.fields.length && object.areaParams) {
        for (const field of schema.fields) {
          const val = object.areaParams[field.key]
          if (val === undefined) continue
          if (field.kind === 'boolean') {
            result[field.key] = Boolean(val)
          } else if (field.kind === 'int') {
            const n = Number(val)
            result[field.key] = Number.isFinite(n) ? Math.round(n) : field.defaultValue
          } else if (field.kind === 'number') {
            const n = Number(val)
            result[field.key] = Number.isFinite(n) ? n : field.defaultValue
          } else {
            result[field.key] = String(val)
          }
        }
      }
    }
    if (object.start && object.end) {
      result.points = fmtPoints([object.start.x, object.start.y, object.end.x, object.end.y])
      if (object.modified || 'pose' in result) {
        const cx = !object.modified && object.position ? object.position.x : (object.start.x + object.end.x) / 2
        const cy = !object.modified && object.position ? object.position.y : (object.start.y + object.end.y) / 2
        const lineYaw = object.modified
          ? (Math.atan2(object.end.y - object.start.y, object.end.x - object.start.x) * 180) / Math.PI
          : object.yaw || 0
        result.pose = fmtPose(cx, cy, lineYaw)
      }
    } else if (object.polygon && object.polygon.length >= 3) {
      const flat: number[] = []
      let sumX = 0
      let sumY = 0
      for (const pt of object.polygon) {
        flat.push(pt.x, pt.y)
        sumX += pt.x
        sumY += pt.y
      }
      result.points = fmtPoints(flat)
      if (object.modified || 'pose' in result) {
        const cx =
          !object.modified && object.position
            ? object.position.x
            : sumX / object.polygon.length
        const cy =
          !object.modified && object.position
            ? object.position.y
            : sumY / object.polygon.length
        result.pose = fmtPose(cx, cy, object.yaw || 0)
      }
    } else if (object.min && object.max) {
      result.points = fmtPoints([object.min.x, object.min.y, object.max.x, object.max.y])
      if (object.modified || 'pose' in result) {
        const cx = !object.modified && object.position ? object.position.x : (object.min.x + object.max.x) / 2
        const cy = !object.modified && object.position ? object.position.y : (object.min.y + object.max.y) / 2
        result.pose = fmtPose(cx, cy, object.yaw || 0)
      }
    } else if (object.position && (object.modified || 'pose' in result)) {
      result.pose = fmtPose(object.position.x, object.position.y, object.yaw || 0)
    }
    return result
  }

  const result: Record<string, unknown> = { ...deepClonePlain(object.source), name: object.name }

  if (object.kind === 'feature-line' && object.start && object.end) {
    result.points = fmtPoints([object.start.x, object.start.y, object.end.x, object.end.y])
    result.pose = fmtPose(
      (object.start.x + object.end.x) / 2,
      (object.start.y + object.end.y) / 2,
      (Math.atan2(object.end.y - object.start.y, object.end.x - object.start.x) * 180) / Math.PI
    )
    return result
  }

  if (object.kind === 'zone' && object.min && object.max) {
    result.points = fmtPoints([object.min.x, object.min.y, object.max.x, object.max.y])
    result.pose = fmtPose(
      (object.min.x + object.max.x) / 2,
      (object.min.y + object.max.y) / 2,
      object.yaw || 0
    )
    return result
  }

  if (object.position) {
    result.pose = fmtPose(object.position.x, object.position.y, object.yaw || 0)
    if (object.kind === 'reflector' || object.kind === 'pole') {
      result.points = fmtPoints([
        object.position.x,
        object.position.y,
        object.position.x,
        object.position.y
      ])
    }
    if (object.kind === 'goal' && object.allowPassingThrough !== undefined) {
      result.allowPassingThrough = object.allowPassingThrough
    }
    if (object.kind === 'path') {
      if (object.liftWarehouse !== undefined) {
        result.LiftWarehouse = object.liftWarehouse
      }
      const conns = (object.connections || [])
        .filter((c) => c && typeof c.name === 'string' && c.name.trim())
        .map((conn) => {
          const targetName = conn.name.trim()
          const targetPt = pathPoseByName.get(targetName)
          const autoCost =
            targetPt && object.position
              ? Math.round(Math.hypot(targetPt.x - object.position.x, targetPt.y - object.position.y))
              : 1000
          const cost =
            conn.cost !== undefined && Number.isFinite(Number(conn.cost))
              ? Number(conn.cost)
              : autoCost
          const posture =
            typeof conn.posture === 'string' && conn.posture.trim()
              ? conn.posture.trim()
              : '::F'
          const type = Number(conn.type) === 1 ? 1 : 0
          const out: Record<string, unknown> = {
            ...(conn.extra ? deepClonePlain(conn.extra) : {}),
            name: targetName,
            cost,
            posture,
            type
          }
          const hasCtrl =
            type === 1 ||
            conn.x1 !== undefined ||
            conn.y1 !== undefined ||
            conn.x2 !== undefined ||
            conn.y2 !== undefined
          if (hasCtrl) {
            out.x1 = Number.isFinite(Number(conn.x1)) ? Math.round(Number(conn.x1)) : 0
            out.y1 = Number.isFinite(Number(conn.y1)) ? Math.round(Number(conn.y1)) : 0
            out.x2 = Number.isFinite(Number(conn.x2)) ? Math.round(Number(conn.x2)) : 0
            out.y2 = Number.isFinite(Number(conn.y2)) ? Math.round(Number(conn.y2)) : 0
          }
          return out
        })

      result.connections = conns
      // 同步兼容车端 UMCL-v3 平铺字段：保留原生 costs 数组/字符串类型与 4 元组 bezier 格式
      result.vertex = conns.map((c) => String(c.name)).join(' ')
      result.costs =
        typeof object.source.costs === 'string'
          ? conns.map((c) => String(c.cost)).join(' ')
          : conns.map((c) => Number(c.cost))
      result.postures = conns.map((c) => String(c.posture)).join(' ')
      const hasBezier = conns.some((c) => Number(c.type) === 1)
      if (hasBezier) {
        result.bezier = conns
          .map((c) =>
            Number(c.type) === 1
              ? `${Number(c.x1) || 0} ${Number(c.y1) || 0} ${Number(c.x2) || 0} ${Number(c.y2) || 0}`
              : '0 0 0 0'
          )
          .join(' ')
      } else if ('bezier' in result) {
        result.bezier = ''
      }
    }
  }
  return result
}

const KNOWN_CONN_KEYS = new Set(['name', 'cost', 'posture', 'type', 'x1', 'y1', 'x2', 'y2'])

function parseConnections(entry: any): Conn[] {
  if (Array.isArray(entry.connections)) {
    return entry.connections.flatMap((conn: any) => {
      if (!conn || typeof conn.name !== 'string' || !conn.name) return []
      const item: Conn = { name: conn.name }
      for (const key of ['cost', 'posture', 'type', 'x1', 'y1', 'x2', 'y2'] as const) {
        if (conn[key] !== undefined) (item as any)[key] = conn[key]
      }
      const extra: Record<string, unknown> = {}
      let hasExtra = false
      for (const [k, v] of Object.entries(conn)) {
        if (!KNOWN_CONN_KEYS.has(k)) {
          extra[k] = deepClonePlain(v)
          hasExtra = true
        }
      }
      if (hasExtra) item.extra = extra
      return [item]
    })
  }
  if (typeof entry.vertex !== 'string') return []
  const names = entry.vertex.split(/\s+/).filter(Boolean)
  const costs: unknown[] = Array.isArray(entry.costs)
    ? entry.costs
    : typeof entry.costs === 'string'
      ? entry.costs.trim().split(/\s+/)
      : []
  const postures = typeof entry.postures === 'string' ? entry.postures.trim().split(/\s+/) : []
  const bezierNums =
    typeof entry.bezier === 'string' && entry.bezier.trim()
      ? entry.bezier.trim().split(/\s+/).map(Number)
      : []
  return names.map((name: string, idx: number) => {
    const c: Conn = { name }
    const costNum = Number(costs[idx])
    if (Number.isFinite(costNum)) c.cost = costNum
    if (postures[idx]) c.posture = postures[idx]
    if (bezierNums.length >= (idx + 1) * 4) {
      const b0 = bezierNums[idx * 4]
      const b1 = bezierNums[idx * 4 + 1]
      const b2 = bezierNums[idx * 4 + 2]
      const b3 = bezierNums[idx * 4 + 3]
      if ([b0, b1, b2, b3].every(Number.isFinite) && (b0 || b1 || b2 || b3)) {
        c.type = 1
        c.x1 = b0
        c.y1 = b1
        c.x2 = b2
        c.y2 = b3
      }
    }
    return c
  })
}

function pointList(value: unknown): Pt[] {
  if (typeof value !== 'string') return []
  const numbers = value.trim().split(/\s+/).map(Number)
  if (!numbers.length || numbers.length % 2 || numbers.some((item) => !Number.isFinite(item))) return []
  const points: Pt[] = []
  for (let index = 0; index < numbers.length; index += 2) {
    points.push({ x: numbers[index], y: numbers[index + 1] })
  }
  return points
}

function posePoint(value: unknown): Pt | null {
  const parts = String(value || '').trim().split(/\s+/)
  if (parts.length < 2) return null
  const x = Number(parts[0])
  const y = Number(parts[1])
  return Number.isFinite(x) && Number.isFinite(y) ? { x, y } : null
}

function poseYaw(value: unknown): number {
  const parts = String(value || '').trim().split(/\s+/)
  const yaw = parts.length > 2 ? Number(parts[2]) : 0
  return Number.isFinite(yaw) ? yaw : 0
}

function fmtPoints(values: number[]): string {
  return values.map((value) => String(Math.round(value))).join(' ')
}

function fmtPose(x: number, y: number, yaw: number): string {
  const text = (Math.round(yaw * 100) / 100).toString()
  return `${Math.round(x)} ${Math.round(y)} ${text}`
}

function deepClonePlain<T>(value: T): T {
  if (value === null || typeof value !== 'object') return value
  if (Array.isArray(value)) return value.map((item) => deepClonePlain(item)) as unknown as T
  const out: Record<string, unknown> = {}
  for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
    out[k] = deepClonePlain(v)
  }
  return out as T
}
