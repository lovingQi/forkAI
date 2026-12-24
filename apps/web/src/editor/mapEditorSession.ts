import {
  EDITABLE_SAFETY_AREA_GROUPS,
  FEATURE_GROUPS,
  PLACE_GROUPS,
  ZONE_GROUPS,
  type Conn,
  type Pt,
  type Sem,
  isEditableSafetyAreaGroup,
  parseUmcl,
  resolutionMm,
  serializeUmcl
} from './umclObjects'
import { createDefaultAreaParams } from './areaSchemas'

export const MAX_POINTS = 2_000_000
export const MAX_RADIUS_MM = 2_000
export const MAX_STROKE_CELLS = 200_000
const MAX_UNDO_DEPTH = 40
const GRID_CELL_MM = 1000
export const DEFAULT_FIRST_QUADRANT_MARGIN_MM = 1000

export type Rigid = { txMm: number; tyMm: number; yawRad: number }
export type MapBounds = { minX: number; maxX: number; minY: number; maxY: number; center: Pt }
export type EdgeRef = { fromUid: string; toUid: string }
export type PickedEdge = {
  fromUid: string
  toUid: string
  fromName: string
  toName: string
  hasReverse: boolean
  conn: Conn
  reverseConn?: Conn
}
export type BezierControls = { x1: number; y1: number; x2: number; y2: number }
export const TANGENT_TOLERANCE_DEG = 0.5
export const STRAIGHT_COLLINEAR_HINT_DEG = 35
export type TangentRayKind = 'bezier' | 'straight-ext' | 'straight-mid'
export type TangentRay = {
  anchor: Pt
  dir: Pt
  maxT?: number
  kind?: TangentRayKind
  label?: string
  otherUid?: string
  otherName?: string
  handleWorld?: Pt
}
export type BezierEndpointTangency = {
  nodeUid: string
  nodeName: string
  nodePos: Pt
  straightUid: string
  straightName: string
  straightPos: Pt
  handleWorld: Pt
  desiredInDir: Pt
  actualInDir: Pt
  angleDiffDeg: number
  isTangent: boolean
}
export type PointTangencyCheck = {
  kind: TangentRayKind
  junctionUid: string
  junctionName: string
  junctionPos: Pt
  bezierOtherUid: string
  bezierOtherName: string
  straightUid: string
  straightName: string
  straightPos: Pt
  exitDir: Pt
  handleWorld: Pt
  angleDiffDeg: number
  isTangent: boolean
}

type Command =
  | { kind: 'points'; undo: () => void; redo: () => void }
  | { kind: 'objects'; before: Sem[]; after: Sem[] }
  | { kind: 'xform'; before: Rigid; after: Rigid; undoPoints: Pt[]; redoPoints: Pt[] }

export class MapEditorSession {
  points: Pt[] = []
  objects: Sem[] = []
  transform: Rigid = { txMm: 0, tyMm: 0, yawRad: 0 }
  readonly base: Rigid
  readonly resolution: number
  readonly sourceMap: Record<string, any>
  dirty = false
  pointsVersion = 1
  private undoStack: Command[] = []
  private redoStack: Command[] = []
  private savedDepth = 0
  private uid = 1
  private dragBefore: Sem[] | null = null

  // 空间网格索引（按 1m×1m 分桶，确保 28 万点下橡皮擦/画笔/矩形删均在毫秒级完成）
  private spatialIndex: Map<string, Pt[]> | null = null
  private spatialKeys: Set<string> | null = null
  private spatialVersion = -1

  constructor(map: Record<string, any>, transform: Rigid) {
    const parsed = parseUmcl(map)
    this.points = parsed.points
    this.objects = parsed.objects
    this.sourceMap = map
    this.base = { ...transform }
    this.transform = { ...transform }
    this.resolution = resolutionMm(Number(map.MapRes) || 50)
    this.uid = this.objects.length + 1
  }

  get canUndo(): boolean {
    return this.undoStack.length > 0
  }

  get canRedo(): boolean {
    return this.redoStack.length > 0
  }

  markSaved() {
    this.savedDepth = this.undoStack.length
    this.dirty = false
  }

  private syncDirty() {
    this.dirty = this.undoStack.length !== this.savedDepth
  }

  private invalidateSpatial() {
    this.pointsVersion += 1
    this.spatialVersion = -1
  }

  private ensureSpatial() {
    if (this.spatialIndex && this.spatialKeys && this.spatialVersion === this.pointsVersion) {
      return
    }
    const buckets = new Map<string, Pt[]>()
    const keys = new Set<string>()
    for (let i = 0; i < this.points.length; i += 1) {
      const pt = this.points[i]
      const bk = bucketKey(pt.x, pt.y)
      let arr = buckets.get(bk)
      if (!arr) {
        arr = []
        buckets.set(bk, arr)
      }
      arr.push(pt)
      keys.add(key(pt))
    }
    this.spatialIndex = buckets
    this.spatialKeys = keys
    this.spatialVersion = this.pointsVersion
  }

  undo() {
    const command = this.undoStack.pop()
    if (!command) return false
    this.apply(command, false)
    this.redoStack.push(command)
    this.syncDirty()
    return true
  }

  redo() {
    const command = this.redoStack.pop()
    if (!command) return false
    this.apply(command, true)
    this.undoStack.push(command)
    this.syncDirty()
    return true
  }

  deleteInRect(a: Pt, b: Pt) {
    const minX = Math.min(a.x, b.x)
    const maxX = Math.max(a.x, b.x)
    const minY = Math.min(a.y, b.y)
    const maxY = Math.max(a.y, b.y)
    this.ensureSpatial()
    const buckets = this.spatialIndex!
    const bx0 = Math.floor(minX / GRID_CELL_MM)
    const bx1 = Math.floor(maxX / GRID_CELL_MM)
    const by0 = Math.floor(minY / GRID_CELL_MM)
    const by1 = Math.floor(maxY / GRID_CELL_MM)

    const hitSet = new Set<Pt>()
    for (let bx = bx0; bx <= bx1; bx += 1) {
      for (let by = by0; by <= by1; by += 1) {
        const list = buckets.get(`${bx}:${by}`)
        if (!list) continue
        for (let i = 0; i < list.length; i += 1) {
          const p = list[i]
          if (p.x >= minX && p.x <= maxX && p.y >= minY && p.y <= maxY) {
            hitSet.add(p)
          }
        }
      }
    }
    if (!hitSet.size) return false
    const kept: Pt[] = []
    for (let i = 0; i < this.points.length; i += 1) {
      const p = this.points[i]
      if (!hitSet.has(p)) kept.push(p)
    }
    this.pushPoints(kept)
    return true
  }

  erase(path: Pt[], radius: number) {
    if (!validRadius(radius) || path.length === 0) return { ok: false, message: '橡皮直径无效' }
    this.ensureSpatial()
    const buckets = this.spatialIndex!
    const r2 = radius * radius
    const hitSet = new Set<Pt>()

    // 仅检测路径各段包围盒覆盖的网格桶，28 万点下耗时 < 3ms
    for (let s = 0; s < path.length; s += 1) {
      const p0 = s === 0 ? path[0] : path[s - 1]
      const p1 = path[s]
      const minX = Math.min(p0.x, p1.x) - radius
      const maxX = Math.max(p0.x, p1.x) + radius
      const minY = Math.min(p0.y, p1.y) - radius
      const maxY = Math.max(p0.y, p1.y) + radius
      const bx0 = Math.floor(minX / GRID_CELL_MM)
      const bx1 = Math.floor(maxX / GRID_CELL_MM)
      const by0 = Math.floor(minY / GRID_CELL_MM)
      const by1 = Math.floor(maxY / GRID_CELL_MM)
      for (let bx = bx0; bx <= bx1; bx += 1) {
        for (let by = by0; by <= by1; by += 1) {
          const list = buckets.get(`${bx}:${by}`)
          if (!list) continue
          for (let i = 0; i < list.length; i += 1) {
            const pt = list[i]
            if (hitSet.has(pt)) continue
            if (distToSegmentSq(pt, p0, p1) <= r2) {
              hitSet.add(pt)
            }
          }
        }
      }
    }

    if (!hitSet.size) return { ok: false, message: '' }
    const kept: Pt[] = []
    for (let i = 0; i < this.points.length; i += 1) {
      const pt = this.points[i]
      if (!hitSet.has(pt)) kept.push(pt)
    }
    this.pushPoints(kept)
    return { ok: true, message: '' }
  }

  paint(path: Pt[], radius: number, mode: 'paint' | 'line') {
    if (!validRadius(radius) || path.length < (mode === 'line' ? 2 : 1)) {
      return { ok: false, message: '尺寸无效' }
    }
    const strokeArea = pathLength(path) * 2 * radius + Math.PI * radius * radius
    const estimate = Math.ceil(strokeArea / (this.resolution * this.resolution)) + 1
    if (estimate > MAX_STROKE_CELLS || this.points.length + estimate > MAX_POINTS) {
      return {
        ok: false,
        message: mode === 'line' ? '这道墙会超过单笔或总点数上限' : '这一笔会超过单笔或总点数上限'
      }
    }
    this.ensureSpatial()
    const existingKeys = this.spatialKeys!
    const stamps =
      mode === 'line'
        ? rasterLine(path[0], path[path.length - 1], radius, this.resolution)
        : rasterPath(path, radius, this.resolution)
    const added: Pt[] = []
    for (let i = 0; i < stamps.length; i += 1) {
      const pt = stamps[i]
      if (existingKeys.has(key(pt))) continue
      added.push(pt)
    }
    if (!added.length) return { ok: false, message: '' }
    if (this.points.length + added.length > MAX_POINTS) {
      return { ok: false, message: '障碍点超过 200 万' }
    }
    const next = this.points.concat(added)
    this.pushPoints(next)
    return { ok: true, message: '' }
  }

  transformBy(txMm: number, tyMm: number, yawDeg: number) {
    const yawRad = (yawDeg * Math.PI) / 180
    if (![txMm, tyMm, yawRad].every(Number.isFinite) || (txMm === 0 && tyMm === 0 && yawRad === 0)) {
      return { ok: false, message: '请输入平移或旋转' }
    }
    const after = compose({ txMm, tyMm, yawRad }, this.transform)
    if (this.hasZones() && !quarter(after.yawRad - this.base.yawRad)) {
      return { ok: false, message: '有功能区或安全区时整图旋转只能是 90° 的整数倍' }
    }
    this.applyTransform({ txMm, tyMm, yawRad }, after)
    return { ok: true, message: '' }
  }

  transformAround(txMm: number, tyMm: number, yawDeg: number, pivot: Pt) {
    if (![txMm, tyMm, yawDeg, pivot.x, pivot.y].every(Number.isFinite)) {
      return { ok: false, message: '请输入平移或旋转' }
    }
    const origin = pivotTransformToOriginRigid(txMm, tyMm, yawDeg, pivot)
    if (Math.abs(origin.txMm) < 1e-6 && Math.abs(origin.tyMm) < 1e-6 && Math.abs(origin.yawRad) < 1e-9) {
      return { ok: false, message: '请输入平移或旋转' }
    }
    return this.transformBy(origin.txMm, origin.tyMm, yawDeg)
  }

  getContentBounds(): MapBounds | null {
    return computeContentBounds(this.points, this.objects)
  }

  getContentHull(): Pt[] {
    return computeContentHull(this.points, this.objects)
  }

  align(): {
    ok: boolean
    changed?: boolean
    message: string
    txMm?: number
    tyMm?: number
    yawDeg?: number
  } {
    if (!this.points.length) return { ok: false, message: '没有可对齐的障碍点' }
    const yawRad = estimateAlignYaw(this.points, this.resolution)
    if (this.hasZones() && !quarter(yawRad)) {
      return {
        ok: false,
        message: '自动对齐需要任意角度旋转，但定位区/安全区仅支持 90° 的整数倍旋转。请使用地图变换的 X/Y 平移。'
      }
    }
    let minX = Infinity
    let minY = Infinity
    for (let i = 0; i < this.points.length; i += 1) {
      const r = rotate(this.points[i], yawRad)
      if (r.x < minX) minX = r.x
      if (r.y < minY) minY = r.y
    }
    const margin = DEFAULT_FIRST_QUADRANT_MARGIN_MM
    const txMm = -minX + margin
    const tyMm = -minY + margin
    const yawDeg = (yawRad * 180) / Math.PI
    if (Math.abs(yawDeg) < 0.05 && Math.abs(txMm) < 1 && Math.abs(tyMm) < 1) {
      return {
        ok: true,
        changed: false,
        message: '当前地图已在第一象限，无需调整',
        txMm: 0,
        tyMm: 0,
        yawDeg: 0
      }
    }
    const res = this.transformBy(txMm, tyMm, yawDeg)
    if (!res.ok) return res
    return {
      ok: true,
      changed: true,
      message: '',
      txMm,
      tyMm,
      yawDeg
    }
  }

  generateUniqueName(group: string): string {
    if (group === 'VelLimitArea') return 'V500'
    if (group === 'TurntableArea') return '90'
    const prefixMap: Record<string, string> = {
      PathPoint: 'p',
      GoalWithHeading: 'G',
      Dock: 'D',
      ChargingPoint: 'C',
      Reflector: 'R',
      Pole: 'L',
      QrCode: 'QR',
      FeatureLine: 'FL',
      ForbiddenArea: 'F',
      ForbiddenLine: 'FLN',
      AvoidArea: 'F-100#B-100#S-50_',
      AvoidFixArea: 'AF',
      VelLimitArea: 'V',
      LaserShrinkArea: 'LS',
      IOSheildArea: 'io',
      OutPalletArea: 'OP',
      DetourArea: 'DT',
      DevComArea: 'DC',
      IOArea: 'ioout',
      FrozenIOArea: 'fio',
      VIOArea: 'vio',
      NoTaskArea: 'NT',
      Door: 'DR'
    }
    if (group === 'AvoidArea') {
      return 'F-100#B-100#S-50'
    }
    const prefix = prefixMap[group] || 'Z'
    const existing = new Set(this.objects.filter((o) => o.group === group).map((o) => o.name))
    let idx = 1
    while (existing.has(`${prefix}${idx}`)) idx += 1
    return `${prefix}${idx}`
  }

  addObject(group: string, center: Pt, options?: { yaw?: number; name?: string; snapPos?: boolean }) {
    const pos =
      options?.snapPos === false
        ? { x: Math.round(center.x), y: Math.round(center.y) }
        : snap(center, this.resolution)
    const object = createObject(group, this.nextUid(), pos)
    if (options?.yaw !== undefined && Number.isFinite(options.yaw)) {
      object.yaw = Math.round(options.yaw * 100) / 100
    }
    const requested = options?.name?.trim() || ''
    if (
      group === 'PathPoint' &&
      requested &&
      this.objects.some((o) => o.kind === 'path' && o.name === requested)
    ) {
      object.name = this.generateUniqueName(group)
    } else {
      object.name = requested || this.generateUniqueName(group)
    }
    const after = this.objects.concat(object)
    this.pushObjects(after)
    return object.uid
  }

  addRectObject(group: string, a: Pt, b: Pt, options?: { name?: string; snapPos?: boolean }) {
    const p1 = options?.snapPos === false ? { x: Math.round(a.x), y: Math.round(a.y) } : snap(a, this.resolution)
    const p2 = options?.snapPos === false ? { x: Math.round(b.x), y: Math.round(b.y) } : snap(b, this.resolution)
    const minSpan = Math.max(this.resolution * 2, 100)
    let minX = Math.min(p1.x, p2.x)
    let maxX = Math.max(p1.x, p2.x)
    let minY = Math.min(p1.y, p2.y)
    let maxY = Math.max(p1.y, p2.y)
    if (maxX - minX < minSpan || maxY - minY < minSpan) {
      // 单击未拖拽时回退到 2m×2m 默认框，保证有效宽高
      minX = p1.x - 1000
      maxX = p1.x + 1000
      minY = p1.y - 1000
      maxY = p1.y + 1000
    }
    const center = { x: (minX + maxX) / 2, y: (minY + maxY) / 2 }
    const object = createObject(group, this.nextUid(), center)
    object.min = { x: minX, y: minY }
    object.max = { x: maxX, y: maxY }
    if (object.kind === 'safety-area') {
      object.position = center
      object.modified = true
    }
    object.name = options?.name?.trim() || this.generateUniqueName(group)
    this.pushObjects(this.objects.concat(object))
    return object.uid
  }

  addPolygonObject(group: string, vertices: Pt[], options?: { name?: string; snapPos?: boolean }) {
    if (vertices.length < 3) return ''
    const pts = vertices.map((pt) =>
      options?.snapPos === false ? { x: Math.round(pt.x), y: Math.round(pt.y) } : snap(pt, this.resolution)
    )
    const bounds = computePointsBounds(pts)
    const center = { x: (bounds.min.x + bounds.max.x) / 2, y: (bounds.min.y + bounds.max.y) / 2 }
    const object = createObject(group, this.nextUid(), center)
    object.polygon = pts
    object.min = bounds.min
    object.max = bounds.max
    if (object.kind === 'safety-area') {
      object.position = center
      object.modified = true
    }
    object.name = options?.name?.trim() || this.generateUniqueName(group)
    this.pushObjects(this.objects.concat(object))
    return object.uid
  }

  addLineObject(group: string, start: Pt, end: Pt, options?: { name?: string; snapPos?: boolean }) {
    const s = options?.snapPos === false ? { x: Math.round(start.x), y: Math.round(start.y) } : snap(start, this.resolution)
    let e = options?.snapPos === false ? { x: Math.round(end.x), y: Math.round(end.y) } : snap(end, this.resolution)
    if (dist(s, e) < Math.max(this.resolution, 50)) {
      e = { x: s.x + 1000, y: s.y }
    }
    const center = { x: (s.x + e.x) / 2, y: (s.y + e.y) / 2 }
    const object = createObject(group, this.nextUid(), center)
    object.start = s
    object.end = e
    if (object.kind === 'safety-area') {
      object.position = center
      object.modified = true
    }
    object.name = options?.name?.trim() || this.generateUniqueName(group)
    this.pushObjects(this.objects.concat(object))
    return object.uid
  }

  addObjectAtPose(group: string, pose: { x: number; y: number; yaw: number }, name?: string) {
    return this.addObject(group, { x: pose.x, y: pose.y }, { yaw: pose.yaw, name, snapPos: false })
  }

  updateObject(uid: string, patch: Partial<Sem>): { ok: boolean; message?: string } {
    const prev = this.objects.find((o) => o.uid === uid)
    if (!prev || prev.readonly) return { ok: false }
    const oldName = prev.name
    const nextName = patch.name !== undefined ? patch.name.trim() : oldName
    if (
      prev.kind === 'path' &&
      nextName &&
      nextName !== oldName &&
      this.objects.some((o) => o.uid !== uid && o.kind === 'path' && o.name === nextName)
    ) {
      return { ok: false, message: `路径点名称「${nextName}」已存在，请使用唯一名称` }
    }
    const renamedPath = prev.kind === 'path' && nextName && oldName && nextName !== oldName
    const movedPath = prev.kind === 'path' && !!prev.position && !!patch.position
    const moveDx = movedPath ? patch.position!.x - prev.position!.x : 0
    const moveDy = movedPath ? patch.position!.y - prev.position!.y : 0
    const hasMoveDelta = Math.abs(moveDx) > 1e-6 || Math.abs(moveDy) > 1e-6
    const prevConnByName = new Map<string, Conn>()
    if (hasMoveDelta && prev.connections?.length) {
      for (const c of prev.connections) {
        if (c.name && !prevConnByName.has(c.name)) prevConnByName.set(c.name, c)
      }
    }

    const after = this.objects.map((object) => {
      if (object.uid === uid) {
        const merged: Sem = {
          ...object,
          ...patch,
          ...(patch.name !== undefined ? { name: nextName } : {})
        }
        if (hasMoveDelta && merged.kind === 'path' && merged.connections?.length) {
          merged.connections = merged.connections.map((c) => {
            if (!isBezierConn(c)) return c
            const prevConn = prevConnByName.get(c.name)
            const ctrlUnedited =
              !patch.connections ||
              (!!prevConn &&
                (Number(prevConn.x1) || 0) === (Number(c.x1) || 0) &&
                (Number(prevConn.y1) || 0) === (Number(c.y1) || 0) &&
                (Number(prevConn.x2) || 0) === (Number(c.x2) || 0) &&
                (Number(prevConn.y2) || 0) === (Number(c.y2) || 0))
            if (!ctrlUnedited) return c
            return {
              ...c,
              x2: Math.round((Number(c.x2) || 0) - moveDx),
              y2: Math.round((Number(c.y2) || 0) - moveDy)
            }
          })
        }
        if (merged.kind === 'safety-area') {
          merged.modified = true
          if (merged.polygon && merged.polygon.length >= 3) {
            const b = computePointsBounds(merged.polygon)
            merged.min = b.min
            merged.max = b.max
            merged.position = { x: (b.min.x + b.max.x) / 2, y: (b.min.y + b.max.y) / 2 }
          } else if (merged.min && merged.max) {
            merged.position = {
              x: (merged.min.x + merged.max.x) / 2,
              y: (merged.min.y + merged.max.y) / 2
            }
          } else if (merged.start && merged.end) {
            merged.position = {
              x: (merged.start.x + merged.end.x) / 2,
              y: (merged.start.y + merged.end.y) / 2
            }
          }
        }
        return merged
      }
      if ((renamedPath || hasMoveDelta) && object.kind === 'path' && object.connections?.length) {
        let touched = false
        const conns = object.connections.map((c) => {
          if (c.name !== oldName) return c
          let nextConn = c
          if (renamedPath) {
            touched = true
            const posture =
              nextConn.posture && nextConn.posture.startsWith(`${oldName}:`)
                ? `${nextName}${nextConn.posture.slice(oldName.length)}`
                : nextConn.posture
            nextConn = { ...nextConn, name: nextName, posture }
          }
          if (hasMoveDelta && isBezierConn(nextConn)) {
            touched = true
            nextConn = {
              ...nextConn,
              x2: Math.round((Number(nextConn.x2) || 0) + moveDx),
              y2: Math.round((Number(nextConn.y2) || 0) + moveDy)
            }
          }
          return nextConn
        })
        if (touched) return { ...object, connections: conns }
      }
      return object
    })
    this.pushObjects(after)
    return { ok: true }
  }

  removeObject(uid: string) {
    const target = this.objects.find((o) => o.uid === uid)
    if (!target || target.readonly) return
    const removedPathName = target.kind === 'path' ? target.name : ''
    const after = this.objects
      .filter((object) => object.uid !== uid)
      .map((object) => {
        if (removedPathName && object.kind === 'path' && object.connections?.length) {
          const nextConns = object.connections.filter((c) => c.name !== removedPathName)
          if (nextConns.length !== object.connections.length) {
            return { ...object, connections: nextConns }
          }
        }
        return object
      })
    this.pushObjects(after)
  }

  togglePathConnection(
    fromUid: string,
    toUid: string,
    options: { bidirectional?: boolean; postureDir?: 'F' | 'B' | 'O'; curve?: boolean } = {}
  ): { ok: boolean; action: 'added' | 'removed' | 'noop'; message: string } {
    if (fromUid === toUid) return { ok: false, action: 'noop', message: '不能连接同一个路径点' }
    const fromObj = this.objects.find((o) => o.uid === fromUid && o.kind === 'path')
    const toObj = this.objects.find((o) => o.uid === toUid && o.kind === 'path')
    if (!fromObj || !toObj || !fromObj.position || !toObj.position) {
      return { ok: false, action: 'noop', message: '请选择两个有效路径点' }
    }
    if (!fromObj.name.trim() || !toObj.name.trim()) {
      return { ok: false, action: 'noop', message: '路径点缺少名称，请先命名后再连线' }
    }

    const bidirectional = options.bidirectional !== false
    const dir = options.postureDir || 'F'
    const isCurve = !!options.curve
    const cost = Math.round(dist(fromObj.position, toObj.position))
    const existsForward = (fromObj.connections || []).some((c) => c.name === toObj.name)

    const after = cloneObjects(this.objects)
    const a = after.find((o) => o.uid === fromUid)!
    const b = after.find((o) => o.uid === toUid)!
    a.connections = a.connections || []
    b.connections = b.connections || []

    if (existsForward) {
      a.connections = a.connections.filter((c) => c.name !== toObj.name)
      if (bidirectional) {
        b.connections = b.connections.filter((c) => c.name !== fromObj.name)
      }
      this.pushObjects(after)
      return {
        ok: true,
        action: 'removed',
        message: `已断开 ${fromObj.name} ${bidirectional ? '⇄' : '→'} ${toObj.name}`
      }
    }

    const fwdCtrl = isCurve
      ? this.computeTangentBezierControls(fromUid, toUid) ||
        computeDefaultBezierControls(fromObj.position, toObj.position)
      : null
    a.connections.push({
      name: toObj.name,
      cost,
      posture: `::${dir}`,
      type: isCurve ? 1 : 0,
      ...(fwdCtrl ? fwdCtrl : {})
    })
    if (bidirectional && !b.connections.some((c) => c.name === fromObj.name)) {
      const revCtrl = fwdCtrl ? mirrorBezierControls(fromObj.position, toObj.position, fwdCtrl) : null
      b.connections.push({
        name: fromObj.name,
        cost,
        posture: `::${dir}`,
        type: isCurve ? 1 : 0,
        ...(revCtrl ? revCtrl : {})
      })
    }
    this.pushObjects(after)
    return {
      ok: true,
      action: 'added',
      message: `已${isCurve ? '弯道' : ''}连接 ${fromObj.name} ${bidirectional ? '⇄' : '→'} ${toObj.name}（${(cost / 1000).toFixed(2)}m）`
    }
  }

  ensurePathConnection(
    fromUid: string,
    toUid: string,
    options: { bidirectional?: boolean; postureDir?: 'F' | 'B' | 'O'; curve?: boolean } = {}
  ): { ok: boolean; added: boolean; message: string } {
    if (fromUid === toUid) return { ok: false, added: false, message: '' }
    const fromObj = this.objects.find((o) => o.uid === fromUid && o.kind === 'path')
    const toObj = this.objects.find((o) => o.uid === toUid && o.kind === 'path')
    if (!fromObj || !toObj || !fromObj.position || !toObj.position || !fromObj.name || !toObj.name) {
      return { ok: false, added: false, message: '' }
    }
    const bidirectional = options.bidirectional !== false
    const dir = options.postureDir || 'F'
    const isCurve = !!options.curve
    const cost = Math.round(dist(fromObj.position, toObj.position))

    const after = cloneObjects(this.objects)
    const a = after.find((o) => o.uid === fromUid)!
    const b = after.find((o) => o.uid === toUid)!
    a.connections = a.connections || []
    b.connections = b.connections || []

    let changed = false
    const fwdCtrl = isCurve
      ? this.computeTangentBezierControls(fromUid, toUid) ||
        computeDefaultBezierControls(fromObj.position, toObj.position)
      : null
    if (!a.connections.some((c) => c.name === toObj.name)) {
      a.connections.push({
        name: toObj.name,
        cost,
        posture: `::${dir}`,
        type: isCurve ? 1 : 0,
        ...(fwdCtrl ? fwdCtrl : {})
      })
      changed = true
    }
    if (bidirectional && !b.connections.some((c) => c.name === fromObj.name)) {
      const revCtrl = fwdCtrl ? mirrorBezierControls(fromObj.position, toObj.position, fwdCtrl) : null
      b.connections.push({
        name: fromObj.name,
        cost,
        posture: `::${dir}`,
        type: isCurve ? 1 : 0,
        ...(revCtrl ? revCtrl : {})
      })
      changed = true
    }
    if (!changed) return { ok: true, added: false, message: '' }
    this.pushObjects(after)
    return {
      ok: true,
      added: true,
      message: `已连接 ${fromObj.name} ${bidirectional ? '⇄' : '→'} ${toObj.name}`
    }
  }

  getPathEdge(fromUid: string, toUid: string): PickedEdge | null {
    const fromObj = this.objects.find((o) => o.uid === fromUid && o.kind === 'path')
    const toObj = this.objects.find((o) => o.uid === toUid && o.kind === 'path')
    if (!fromObj || !toObj) return null
    const conn = (fromObj.connections || []).find((c) => c.name === toObj.name)
    if (!conn) return null
    const reverseConn = (toObj.connections || []).find((c) => c.name === fromObj.name)
    return {
      fromUid,
      toUid,
      fromName: fromObj.name,
      toName: toObj.name,
      hasReverse: !!reverseConn,
      conn,
      reverseConn
    }
  }

  pickPathEdge(
    world: Pt,
    tolerance: number,
    allow: (object: Sem) => boolean = () => true
  ): PickedEdge | null {
    const byName = new Map<string, Sem>()
    for (const obj of this.objects) {
      if (obj.kind === 'path' && obj.name && obj.position && allow(obj)) {
        byName.set(obj.name, obj)
      }
    }
    let best: { edge: PickedEdge; dist: number } | null = null
    for (const fromObj of byName.values()) {
      const a = fromObj.position!
      for (const conn of fromObj.connections || []) {
        const toObj = byName.get(conn.name)
        if (!toObj?.position) continue
        const b = toObj.position
        let d = Infinity
        if (isBezierConn(conn)) {
          const c1 = { x: a.x + (Number(conn.x1) || 0), y: a.y + (Number(conn.y1) || 0) }
          const c2 = { x: a.x + (Number(conn.x2) || 0), y: a.y + (Number(conn.y2) || 0) }
          const samples = sampleCubicBezier(a, c1, c2, b, 20)
          for (let i = 1; i < samples.length; i += 1) {
            const segD = Math.sqrt(distToSegmentSq(world, samples[i - 1], samples[i]))
            if (segD < d) d = segD
          }
        } else {
          d = Math.sqrt(distToSegmentSq(world, a, b))
        }
        if (d <= tolerance && (!best || d < best.dist)) {
          const reverseConn = (toObj.connections || []).find((c) => c.name === fromObj.name)
          best = {
            dist: d,
            edge: {
              fromUid: fromObj.uid,
              toUid: toObj.uid,
              fromName: fromObj.name,
              toName: toObj.name,
              hasReverse: !!reverseConn,
              conn,
              reverseConn
            }
          }
        }
      }
    }
    return best ? best.edge : null
  }

  updatePathEdge(
    fromUid: string,
    toUid: string,
    patch: {
      bidirectional?: boolean
      postureDir?: 'F' | 'B' | 'O'
      type?: 0 | 1
      x1?: number
      y1?: number
      x2?: number
      y2?: number
      cost?: number
      resetCurve?: boolean
      alignTangents?: boolean
      reverseDirection?: boolean
      syncReverse?: boolean
    }
  ): { ok: boolean; edge?: EdgeRef; message?: string } {
    const after = cloneObjects(this.objects)
    const a = after.find((o) => o.uid === fromUid && o.kind === 'path')
    const b = after.find((o) => o.uid === toUid && o.kind === 'path')
    if (!a || !b || !a.position || !b.position) return { ok: false }
    a.connections = a.connections || []
    b.connections = b.connections || []
    const fwdIdx = a.connections.findIndex((c) => c.name === b.name)
    if (fwdIdx < 0) return { ok: false }

    const fwd = a.connections[fwdIdx]
    const revIdx = b.connections.findIndex((c) => c.name === a.name)
    let rev = revIdx >= 0 ? b.connections[revIdx] : undefined

    // 单向反向：把 A->B 翻转成 B->A（弯道同步镜像控制点）
    if (patch.reverseDirection && !rev) {
      const flipped: Conn = { ...fwd, name: a.name }
      if (isBezierConn(fwd)) {
        const m = mirrorBezierControls(a.position, b.position, {
          x1: Number(fwd.x1) || 0,
          y1: Number(fwd.y1) || 0,
          x2: Number(fwd.x2) || 0,
          y2: Number(fwd.y2) || 0
        })
        flipped.type = 1
        flipped.x1 = m.x1
        flipped.y1 = m.y1
        flipped.x2 = m.x2
        flipped.y2 = m.y2
      }
      a.connections.splice(fwdIdx, 1)
      b.connections.push(flipped)
      this.pushObjects(after)
      return { ok: true, edge: { fromUid: toUid, toUid: fromUid }, message: `已反转方向为 ${b.name} → ${a.name}` }
    }

    if (patch.postureDir) {
      fwd.posture = replacePostureDir(fwd.posture, patch.postureDir)
      if (rev && patch.syncReverse !== false) {
        rev.posture = replacePostureDir(rev.posture, patch.postureDir)
      }
    }

    if (patch.cost !== undefined && Number.isFinite(patch.cost)) {
      fwd.cost = Math.round(patch.cost)
      if (rev && patch.syncReverse !== false) rev.cost = Math.round(patch.cost)
    }

    if (patch.type === 0) {
      fwd.type = 0
      delete fwd.x1
      delete fwd.y1
      delete fwd.x2
      delete fwd.y2
      if (rev && patch.syncReverse !== false) {
        rev.type = 0
        delete rev.x1
        delete rev.y1
        delete rev.x2
        delete rev.y2
      }
    } else if (patch.alignTangents) {
      const tangency = this.getBezierEdgeTangency(fromUid, toUid)
      if (!tangency.start && !tangency.end) {
        return { ok: false, message: '当前弯道两端暂无相邻直线路径' }
      }
      const fallback =
        this.computeTangentBezierControls(fromUid, toUid) ||
        computeDefaultBezierControls(a.position, b.position)
      const curC1 = isBezierConn(fwd)
        ? { x: a.position.x + (Number(fwd.x1) || 0), y: a.position.y + (Number(fwd.y1) || 0) }
        : { x: a.position.x + fallback.x1, y: a.position.y + fallback.y1 }
      const curC2 = isBezierConn(fwd)
        ? { x: a.position.x + (Number(fwd.x2) || 0), y: a.position.y + (Number(fwd.y2) || 0) }
        : { x: a.position.x + fallback.x2, y: a.position.y + fallback.y2 }
      const fbLen1 = Math.hypot(fallback.x1, fallback.y1)
      const fbLen2 = Math.hypot(
        a.position.x + fallback.x2 - b.position.x,
        a.position.y + fallback.y2 - b.position.y
      )
      const nextC1 = tangency.start
        ? (() => {
            const curLen = dist(curC1, a.position)
            const len = curLen >= 100 ? curLen : Math.max(150, fbLen1)
            return {
              x: a.position.x + tangency.start.desiredInDir.x * len,
              y: a.position.y + tangency.start.desiredInDir.y * len
            }
          })()
        : curC1
      const nextC2 = tangency.end
        ? (() => {
            const curLen = dist(curC2, b.position)
            const len = curLen >= 100 ? curLen : Math.max(150, fbLen2)
            return {
              x: b.position.x + tangency.end.desiredInDir.x * len,
              y: b.position.y + tangency.end.desiredInDir.y * len
            }
          })()
        : curC2
      fwd.type = 1
      fwd.x1 = Math.round(nextC1.x - a.position.x)
      fwd.y1 = Math.round(nextC1.y - a.position.y)
      fwd.x2 = Math.round(nextC2.x - a.position.x)
      fwd.y2 = Math.round(nextC2.y - a.position.y)
      if (rev && patch.syncReverse !== false) {
        const m = mirrorBezierControls(a.position, b.position, {
          x1: fwd.x1,
          y1: fwd.y1,
          x2: fwd.x2,
          y2: fwd.y2
        })
        rev.type = 1
        rev.x1 = m.x1
        rev.y1 = m.y1
        rev.x2 = m.x2
        rev.y2 = m.y2
      }
      this.pushObjects(after)
      const sides = [tangency.start?.nodeName, tangency.end?.nodeName].filter(Boolean).join(' / ')
      return {
        ok: true,
        edge: { fromUid, toUid },
        message: `已对齐 ${sides} 端切线`
      }
    } else if (patch.type === 1 || patch.resetCurve) {
      const def =
        this.computeTangentBezierControls(fromUid, toUid) ||
        computeDefaultBezierControls(a.position, b.position)
      const useDef = patch.resetCurve || !isBezierConn(fwd)
      fwd.type = 1
      fwd.x1 = patch.x1 !== undefined ? Math.round(patch.x1) : useDef ? def.x1 : Math.round(Number(fwd.x1) || 0)
      fwd.y1 = patch.y1 !== undefined ? Math.round(patch.y1) : useDef ? def.y1 : Math.round(Number(fwd.y1) || 0)
      fwd.x2 = patch.x2 !== undefined ? Math.round(patch.x2) : useDef ? def.x2 : Math.round(Number(fwd.x2) || 0)
      fwd.y2 = patch.y2 !== undefined ? Math.round(patch.y2) : useDef ? def.y2 : Math.round(Number(fwd.y2) || 0)
      if (rev && patch.syncReverse !== false) {
        const m = mirrorBezierControls(a.position, b.position, {
          x1: fwd.x1,
          y1: fwd.y1,
          x2: fwd.x2,
          y2: fwd.y2
        })
        rev.type = 1
        rev.x1 = m.x1
        rev.y1 = m.y1
        rev.x2 = m.x2
        rev.y2 = m.y2
      }
    } else if (
      patch.x1 !== undefined ||
      patch.y1 !== undefined ||
      patch.x2 !== undefined ||
      patch.y2 !== undefined
    ) {
      fwd.type = 1
      if (patch.x1 !== undefined) fwd.x1 = Math.round(patch.x1)
      if (patch.y1 !== undefined) fwd.y1 = Math.round(patch.y1)
      if (patch.x2 !== undefined) fwd.x2 = Math.round(patch.x2)
      if (patch.y2 !== undefined) fwd.y2 = Math.round(patch.y2)
      if (rev && patch.syncReverse !== false) {
        const m = mirrorBezierControls(a.position, b.position, {
          x1: Number(fwd.x1) || 0,
          y1: Number(fwd.y1) || 0,
          x2: Number(fwd.x2) || 0,
          y2: Number(fwd.y2) || 0
        })
        rev.type = 1
        rev.x1 = m.x1
        rev.y1 = m.y1
        rev.x2 = m.x2
        rev.y2 = m.y2
      }
    }

    if (patch.bidirectional === true && !rev) {
      const cost = fwd.cost !== undefined ? fwd.cost : Math.round(dist(a.position, b.position))
      const posture = fwd.posture || '::F'
      const newRev: Conn = { name: a.name, cost, posture, type: Number(fwd.type) === 1 ? 1 : 0 }
      if (Number(fwd.type) === 1) {
        const m = mirrorBezierControls(a.position, b.position, {
          x1: Number(fwd.x1) || 0,
          y1: Number(fwd.y1) || 0,
          x2: Number(fwd.x2) || 0,
          y2: Number(fwd.y2) || 0
        })
        newRev.x1 = m.x1
        newRev.y1 = m.y1
        newRev.x2 = m.x2
        newRev.y2 = m.y2
      }
      b.connections.push(newRev)
      rev = newRev
    } else if (patch.bidirectional === false && revIdx >= 0) {
      b.connections.splice(revIdx, 1)
    }

    this.pushObjects(after)
    return { ok: true, edge: { fromUid, toUid } }
  }

  setPathEdgeBezierLive(
    fromUid: string,
    toUid: string,
    ctrl: BezierControls,
    syncReverse = true
  ): boolean {
    const a = this.objects.find((o) => o.uid === fromUid && o.kind === 'path')
    const b = this.objects.find((o) => o.uid === toUid && o.kind === 'path')
    if (!a?.position || !b?.position) return false
    const fwd = (a.connections || []).find((c) => c.name === b.name)
    if (!fwd) return false
    fwd.type = 1
    fwd.x1 = Math.round(ctrl.x1)
    fwd.y1 = Math.round(ctrl.y1)
    fwd.x2 = Math.round(ctrl.x2)
    fwd.y2 = Math.round(ctrl.y2)
    if (syncReverse) {
      const rev = (b.connections || []).find((c) => c.name === a.name)
      if (rev) {
        const m = mirrorBezierControls(a.position, b.position, {
          x1: fwd.x1,
          y1: fwd.y1,
          x2: fwd.x2,
          y2: fwd.y2
        })
        rev.type = 1
        rev.x1 = m.x1
        rev.y1 = m.y1
        rev.x2 = m.x2
        rev.y2 = m.y2
      }
    }
    return true
  }

  movePathPointLive(uid: string, dx: number, dy: number): boolean {
    const obj = this.objects.find((o) => o.uid === uid && o.kind === 'path')
    if (!obj?.position) return false
    if (Math.abs(dx) < 1e-9 && Math.abs(dy) < 1e-9) return true
    obj.position = { x: obj.position.x + dx, y: obj.position.y + dy }
    syncBezierControlsForMovedPathPoint(this.objects, obj.uid, obj.name, dx, dy)
    return true
  }

  setPathPointPositionLive(uid: string, nextPos: Pt): boolean {
    const obj = this.objects.find((o) => o.uid === uid && o.kind === 'path')
    if (!obj?.position) return false
    const rx = Math.round(nextPos.x)
    const ry = Math.round(nextPos.y)
    const dx = rx - obj.position.x
    const dy = ry - obj.position.y
    if (Math.abs(dx) < 1e-9 && Math.abs(dy) < 1e-9) return true
    obj.position = { x: rx, y: ry }
    syncBezierControlsForMovedPathPoint(this.objects, obj.uid, obj.name, dx, dy, true)
    return true
  }

  computeTangentBezierControls(fromUid: string, toUid: string): BezierControls | null {
    const a = this.objects.find((o) => o.uid === fromUid && o.kind === 'path')
    const b = this.objects.find((o) => o.uid === toUid && o.kind === 'path')
    if (!a?.position || !b?.position) return null
    const chord = { x: b.position.x - a.position.x, y: b.position.y - a.position.y }
    const len = Math.hypot(chord.x, chord.y)
    if (len < 10) return null
    const chordDir = { x: chord.x / len, y: chord.y / len }
    const negChordDir = { x: -chordDir.x, y: -chordDir.y }

    const pickDir = (node: Sem, excludeUid: string, targetDir: Pt): Pt | null => {
      const neighbors = listStraightNeighbors(this.objects, node.uid, excludeUid)
      let best: { dir: Pt; score: number } | null = null
      for (const nb of neighbors) {
        if (!nb.position || !node.position) continue
        const u = unitVec({ x: node.position.x - nb.position.x, y: node.position.y - nb.position.y })
        if (!u) continue
        const score = u.x * targetDir.x + u.y * targetDir.y
        if (!best || score > best.score) best = { dir: u, score }
      }
      return best && best.score > -0.25 ? best.dir : null
    }

    const u1 = pickDir(a, b.uid, chordDir)
    const u2 = pickDir(b, a.uid, negChordDir)
    if (!u1 && !u2) return null

    const reflectAcrossChordPerp = (u: Pt, dirAlongChord: Pt): Pt => {
      const perp = { x: -dirAlongChord.y, y: dirAlongChord.x }
      const cPar = u.x * dirAlongChord.x + u.y * dirAlongChord.y
      const cPerp = u.x * perp.x + u.y * perp.y
      return {
        x: -cPar * dirAlongChord.x + cPerp * perp.x,
        y: -cPar * dirAlongChord.y + cPerp * perp.y
      }
    }

    let dir1 = u1
    let dir2 = u2
    if (dir1 && !dir2) dir2 = reflectAcrossChordPerp(dir1, chordDir)
    if (!dir1 && dir2) dir1 = reflectAcrossChordPerp(dir2, negChordDir)
    if (!dir1 || !dir2) return null

    let d1 = len * 0.38
    let d2 = len * 0.38
    // 求两条切射线的交点 A + t1 * dir1 = B + t2 * dir2
    const det = dir2.x * dir1.y - dir1.x * dir2.y
    if (Math.abs(det) > 0.08) {
      const t1 = (dir2.x * chord.y - dir2.y * chord.x) / det
      const t2 = (dir1.x * chord.y - chord.x * dir1.y) / det
      if (t1 > 0 && t2 > 0 && t1 <= len * 2.5 && t2 <= len * 2.5) {
        const cosTurn = clampNum(dir1.x * -dir2.x + dir1.y * -dir2.y, -1, 1)
        const alpha = Math.acos(cosTurn)
        const tanQuarter = Math.tan(alpha / 4)
        const kappa = clampNum((2 / 3) * (1 - tanQuarter * tanQuarter), 0.35, 0.67)
        d1 = clampNum(t1 * kappa, len * 0.15, len * 0.85)
        d2 = clampNum(t2 * kappa, len * 0.15, len * 0.85)
      }
    }

    const c1 = { x: a.position.x + dir1.x * d1, y: a.position.y + dir1.y * d1 }
    const c2 = { x: b.position.x + dir2.x * d2, y: b.position.y + dir2.y * d2 }
    return {
      x1: Math.round(c1.x - a.position.x),
      y1: Math.round(c1.y - a.position.y),
      x2: Math.round(c2.x - a.position.x),
      y2: Math.round(c2.y - a.position.y)
    }
  }

  getBezierEdgeTangency(
    fromUid: string,
    toUid: string
  ): { start: BezierEndpointTangency | null; end: BezierEndpointTangency | null } {
    const edge = this.getPathEdge(fromUid, toUid)
    if (!edge || !isBezierConn(edge.conn)) return { start: null, end: null }
    const a = this.objects.find((o) => o.uid === fromUid && o.kind === 'path')
    const b = this.objects.find((o) => o.uid === toUid && o.kind === 'path')
    if (!a?.position || !b?.position) return { start: null, end: null }

    const c1 = { x: a.position.x + (Number(edge.conn.x1) || 0), y: a.position.y + (Number(edge.conn.y1) || 0) }
    const c2 = { x: a.position.x + (Number(edge.conn.x2) || 0), y: a.position.y + (Number(edge.conn.y2) || 0) }

    const evalEnd = (
      node: Sem,
      other: Sem,
      handleWorld: Pt,
      fallbackHandle: Pt
    ): BezierEndpointTangency | null => {
      const nodePos = node.position!
      const actualInDir =
        unitVec({ x: handleWorld.x - nodePos.x, y: handleWorld.y - nodePos.y }) ||
        unitVec({ x: fallbackHandle.x - nodePos.x, y: fallbackHandle.y - nodePos.y }) ||
        unitVec({ x: other.position!.x - nodePos.x, y: other.position!.y - nodePos.y })
      if (!actualInDir) return null
      const neighbors = listStraightNeighbors(this.objects, node.uid, other.uid)
      let best: BezierEndpointTangency | null = null
      for (const nb of neighbors) {
        if (!nb.position) continue
        const desiredInDir = unitVec({ x: nodePos.x - nb.position.x, y: nodePos.y - nb.position.y })
        if (!desiredInDir) continue
        const angleDiffDeg = vecAngleDeg(actualInDir, desiredInDir)
        if (!best || angleDiffDeg < best.angleDiffDeg) {
          best = {
            nodeUid: node.uid,
            nodeName: node.name,
            nodePos: { ...nodePos },
            straightUid: nb.uid,
            straightName: nb.name,
            straightPos: { ...nb.position },
            handleWorld: { ...handleWorld },
            desiredInDir,
            actualInDir,
            angleDiffDeg,
            isTangent: angleDiffDeg <= TANGENT_TOLERANCE_DEG
          }
        }
      }
      return best
    }

    return {
      start: evalEnd(a, b, c1, c2),
      end: evalEnd(b, a, c2, c1)
    }
  }

  getBezierHandleSnapRays(fromUid: string, toUid: string, which: 'c1' | 'c2'): TangentRay[] {
    const a = this.objects.find((o) => o.uid === fromUid && o.kind === 'path')
    const b = this.objects.find((o) => o.uid === toUid && o.kind === 'path')
    if (!a?.position || !b?.position) return []
    const node = which === 'c1' ? a : b
    const other = which === 'c1' ? b : a
    const nodePos = node.position!
    const neighbors = listStraightNeighbors(this.objects, node.uid, other.uid)
    const rays: TangentRay[] = []
    for (const nb of neighbors) {
      if (!nb.position) continue
      const dir = unitVec({ x: nodePos.x - nb.position.x, y: nodePos.y - nb.position.y })
      if (!dir) continue
      rays.push({
        anchor: { ...nodePos },
        dir,
        label: `${nb.name}-${node.name}`,
        otherUid: nb.uid,
        otherName: nb.name
      })
    }
    return rays
  }

  getPointTangencyChecks(
    uid: string,
    options?: { includeAllStraight?: boolean }
  ): PointTangencyCheck[] {
    const target = this.objects.find((o) => o.uid === uid && o.kind === 'path')
    if (!target?.position) return []
    const includeAllStraight = !!options?.includeAllStraight
    const checks: PointTangencyCheck[] = []
    const seen = new Set<string>()

    // 情况 1：当前点是直线外端（例如 p4 或 p6），其直连邻点连着贝塞尔曲线（p2-p3）或另一段直线（p4-p5）
    const straightNeighbors = listStraightNeighbors(this.objects, target.uid)
    for (const junction of straightNeighbors) {
      if (!junction.position) continue
      const segDir = unitVec({
        x: target.position.x - junction.position.x,
        y: target.position.y - junction.position.y
      })
      if (!segDir) continue

      // 1a. 邻点连有贝塞尔弯道（p2-p3 -> p4）
      const bzList = listBezierNeighbors(this.objects, junction.uid, target.uid)
      for (const bz of bzList) {
        const dedup = `bezier:${junction.uid}:${bz.other.uid}:${target.uid}`
        if (seen.has(dedup)) continue
        seen.add(dedup)
        const angleDiffDeg = vecAngleDeg(bz.exitDir, segDir)
        checks.push({
          kind: 'bezier',
          junctionUid: junction.uid,
          junctionName: junction.name,
          junctionPos: { ...junction.position },
          bezierOtherUid: bz.other.uid,
          bezierOtherName: bz.other.name,
          straightUid: target.uid,
          straightName: target.name,
          straightPos: { ...target.position },
          exitDir: bz.exitDir,
          handleWorld: bz.handleWorld,
          angleDiffDeg,
          isTangent: angleDiffDeg <= TANGENT_TOLERANCE_DEG
        })
      }

      // 1b. 邻点连有另一段直线（p4-p5 -> p6 共线顺延）
      const prevStraights = listStraightNeighbors(this.objects, junction.uid, target.uid)
      for (const prev of prevStraights) {
        if (!prev.position) continue
        const extDir = unitVec({
          x: junction.position.x - prev.position.x,
          y: junction.position.y - prev.position.y
        })
        if (!extDir) continue
        const angleDiffDeg = vecAngleDeg(extDir, segDir)
        if (!includeAllStraight && angleDiffDeg > STRAIGHT_COLLINEAR_HINT_DEG) continue
        const dedup = `straight-ext:${junction.uid}:${prev.uid}:${target.uid}`
        if (seen.has(dedup)) continue
        seen.add(dedup)
        checks.push({
          kind: 'straight-ext',
          junctionUid: junction.uid,
          junctionName: junction.name,
          junctionPos: { ...junction.position },
          bezierOtherUid: prev.uid,
          bezierOtherName: prev.name,
          straightUid: target.uid,
          straightName: target.name,
          straightPos: { ...target.position },
          exitDir: extDir,
          handleWorld: { ...prev.position },
          angleDiffDeg,
          isTangent: angleDiffDeg <= TANGENT_TOLERANCE_DEG
        })
      }
    }

    // 情况 2：当前点本身就是弯道与直线的交汇点（例如 p3）
    const ownBeziers = listBezierNeighbors(this.objects, target.uid)
    for (const bz of ownBeziers) {
      let best: PointTangencyCheck | null = null
      for (const nb of straightNeighbors) {
        if (!nb.position || nb.uid === bz.other.uid) continue
        const segDir = unitVec({
          x: nb.position.x - target.position.x,
          y: nb.position.y - target.position.y
        })
        if (!segDir) continue
        const angleDiffDeg = vecAngleDeg(bz.exitDir, segDir)
        if (!best || angleDiffDeg < best.angleDiffDeg) {
          best = {
            kind: 'bezier',
            junctionUid: target.uid,
            junctionName: target.name,
            junctionPos: { ...target.position },
            bezierOtherUid: bz.other.uid,
            bezierOtherName: bz.other.name,
            straightUid: nb.uid,
            straightName: nb.name,
            straightPos: { ...nb.position },
            exitDir: bz.exitDir,
            handleWorld: bz.handleWorld,
            angleDiffDeg,
            isTangent: angleDiffDeg <= TANGENT_TOLERANCE_DEG
          }
        }
      }
      if (best) {
        const dedup = `bezier:${best.junctionUid}:${best.bezierOtherUid}:${best.straightUid}`
        if (!seen.has(dedup)) {
          seen.add(dedup)
          checks.push(best)
        }
      }
    }

    // 情况 3：当前点是两段直线的中间点（例如 p4-p5-p6 中的 p5）
    if (straightNeighbors.length >= 2) {
      for (let i = 0; i < straightNeighbors.length; i += 1) {
        const nA = straightNeighbors[i]
        if (!nA.position) continue
        for (let j = i + 1; j < straightNeighbors.length; j += 1) {
          const nB = straightNeighbors[j]
          if (!nB.position) continue
          const dirA = unitVec({
            x: target.position.x - nA.position.x,
            y: target.position.y - nA.position.y
          })
          const dirB = unitVec({
            x: nB.position.x - target.position.x,
            y: nB.position.y - target.position.y
          })
          const lineDir = unitVec({
            x: nB.position.x - nA.position.x,
            y: nB.position.y - nA.position.y
          })
          if (!dirA || !dirB || !lineDir) continue
          const angleDiffDeg = vecAngleDeg(dirA, dirB)
          if (!includeAllStraight && angleDiffDeg > STRAIGHT_COLLINEAR_HINT_DEG) continue
          const dedup = `straight-mid:${target.uid}:${nA.uid}:${nB.uid}`
          if (seen.has(dedup)) continue
          seen.add(dedup)
          checks.push({
            kind: 'straight-mid',
            junctionUid: target.uid,
            junctionName: target.name,
            junctionPos: { ...target.position },
            bezierOtherUid: nA.uid,
            bezierOtherName: nA.name,
            straightUid: nB.uid,
            straightName: nB.name,
            straightPos: { ...nB.position },
            exitDir: lineDir,
            handleWorld: { ...nA.position },
            angleDiffDeg,
            isTangent: angleDiffDeg <= TANGENT_TOLERANCE_DEG
          })
        }
      }
    }

    return checks
  }

  getTangentSnapRaysForPoint(uid: string): Array<TangentRay & { check: PointTangencyCheck }> {
    const checks = this.getPointTangencyChecks(uid, { includeAllStraight: true })
    const rays: Array<TangentRay & { check: PointTangencyCheck }> = []
    for (const check of checks) {
      if (check.kind === 'straight-mid') {
        const span = dist(check.handleWorld, check.straightPos)
        if (span > 120) {
          rays.push({
            anchor: check.handleWorld,
            dir: check.exitDir,
            maxT: span - 50,
            kind: 'straight-mid',
            label: `${check.bezierOtherName}-${check.straightName}`,
            otherUid: check.straightUid,
            otherName: check.straightName,
            handleWorld: check.handleWorld,
            check
          })
        }
      } else if (uid === check.straightUid) {
        rays.push({
          anchor: check.junctionPos,
          dir: check.exitDir,
          kind: check.kind,
          label: `${check.bezierOtherName}-${check.junctionName}`,
          otherUid: check.junctionUid,
          otherName: check.junctionName,
          handleWorld: check.handleWorld,
          check
        })
      } else if (uid === check.junctionUid) {
        rays.push({
          anchor: check.straightPos,
          dir: { x: -check.exitDir.x, y: -check.exitDir.y },
          kind: check.kind,
          label: `${check.bezierOtherName}-${check.junctionName}`,
          otherUid: check.straightUid,
          otherName: check.straightName,
          handleWorld: check.handleWorld,
          check
        })
      }
    }
    return rays
  }

  getTangentSnapRaysForNewPoint(fromUid: string): TangentRay[] {
    const fromObj = this.objects.find((o) => o.uid === fromUid && o.kind === 'path')
    if (!fromObj?.position) return []
    const rays: TangentRay[] = []
    const bzList = listBezierNeighbors(this.objects, fromUid)
    for (const bz of bzList) {
      rays.push({
        anchor: { ...fromObj.position },
        dir: bz.exitDir,
        kind: 'bezier',
        label: `${bz.other.name}-${fromObj.name}`,
        otherUid: bz.other.uid,
        otherName: bz.other.name,
        handleWorld: bz.handleWorld
      })
    }
    const straightList = listStraightNeighbors(this.objects, fromUid)
    for (const prev of straightList) {
      if (!prev.position) continue
      const extDir = unitVec({
        x: fromObj.position.x - prev.position.x,
        y: fromObj.position.y - prev.position.y
      })
      if (!extDir) continue
      rays.push({
        anchor: { ...fromObj.position },
        dir: extDir,
        kind: 'straight-ext',
        label: `${prev.name}-${fromObj.name}`,
        otherUid: prev.uid,
        otherName: prev.name,
        handleWorld: { ...prev.position }
      })
    }
    return rays
  }

  alignPointToTangent(
    uid: string,
    junctionUid: string,
    bezierOtherUid?: string,
    kind?: TangentRayKind
  ): { ok: boolean; message?: string } {
    const checks = this.getPointTangencyChecks(uid, { includeAllStraight: true })
    const match = checks.find(
      (c) =>
        (!kind || c.kind === kind) &&
        c.junctionUid === junctionUid &&
        (!bezierOtherUid || c.bezierOtherUid === bezierOtherUid) &&
        (c.kind === 'straight-mid' ? c.junctionUid === uid : c.straightUid === uid)
    )
    if (!match) return { ok: false, message: '未找到可对齐的切线或共线参考' }

    if (match.kind === 'straight-mid') {
      const span = dist(match.handleWorld, match.straightPos)
      if (span < 100) return { ok: false, message: '两端点距离过近，无法对齐' }
      const rawT =
        (match.junctionPos.x - match.handleWorld.x) * match.exitDir.x +
        (match.junctionPos.y - match.handleWorld.y) * match.exitDir.y
      const t = clampNum(rawT, 50, span - 50)
      const nextPos = {
        x: Math.round(match.handleWorld.x + match.exitDir.x * t),
        y: Math.round(match.handleWorld.y + match.exitDir.y * t)
      }
      const res = this.updateObject(uid, { position: nextPos })
      if (!res.ok) return res
      return {
        ok: true,
        message: `已将 ${match.junctionName} 对齐到 ${match.bezierOtherName}-${match.straightName} 连线`
      }
    }

    const segLen = Math.max(100, dist(match.junctionPos, match.straightPos))
    const nextPos = {
      x: Math.round(match.junctionPos.x + match.exitDir.x * segLen),
      y: Math.round(match.junctionPos.y + match.exitDir.y * segLen)
    }
    const res = this.updateObject(uid, { position: nextPos })
    if (!res.ok) return res
    const targetDesc =
      match.kind === 'bezier'
        ? `${match.bezierOtherName}-${match.junctionName} 出弯切线`
        : `${match.bezierOtherName}-${match.junctionName} 延长线`
    return {
      ok: true,
      message: `已将 ${match.straightName} 对齐到 ${targetDesc}`
    }
  }

  removePathEdge(fromUid: string, toUid: string, bidirectional = true): boolean {
    const after = cloneObjects(this.objects)
    const a = after.find((o) => o.uid === fromUid && o.kind === 'path')
    const b = after.find((o) => o.uid === toUid && o.kind === 'path')
    if (!a || !b) return false
    const beforeA = (a.connections || []).length
    const beforeB = (b.connections || []).length
    a.connections = (a.connections || []).filter((c) => c.name !== b.name)
    if (bidirectional) {
      b.connections = (b.connections || []).filter((c) => c.name !== a.name)
    }
    if (a.connections.length === beforeA && (b.connections || []).length === beforeB) return false
    this.pushObjects(after)
    return true
  }

  beginObjectDrag() {
    this.dragBefore = cloneObjects(this.objects)
  }

  endObjectDrag() {
    if (!this.dragBefore) return false
    const beforeByUid = new Map(this.dragBefore.map((o) => [o.uid, o]))
    const after = cloneObjects(this.objects).map((obj) => {
      if (obj.kind === 'safety-area' && !obj.modified) {
        const prev = beforeByUid.get(obj.uid)
        if (prev && JSON.stringify(prev) !== JSON.stringify(obj)) {
          obj.modified = true
        }
      }
      return obj
    })
    const changed = JSON.stringify(after) !== JSON.stringify(this.dragBefore)
    this.objects = this.dragBefore
    this.dragBefore = null
    if (changed) this.pushObjects(after)
    return changed
  }

  pickAll(
    world: Pt,
    tolerance: number,
    allow: (object: Sem) => boolean = () => true
  ): Sem[] {
    const handles = this.objects.filter(
      (object) => !object.readonly && object.kind !== 'raw' && allow(object) && nearObject(object, world, tolerance)
    )
    const pathPoints = handles.filter((object) => object.kind === 'path')
    const otherPoints = handles.filter(
      (object) =>
        object.kind !== 'path' &&
        object.kind !== 'zone' &&
        object.kind !== 'safety-area' &&
        object.kind !== 'feature-line'
    )
    const lines = handles.filter(
      (object) =>
        object.kind === 'feature-line' ||
        (object.kind === 'safety-area' && !!object.start && !!object.end)
    )
    const areas = handles
      .filter(
        (object) =>
          object.kind === 'zone' ||
          (object.kind === 'safety-area' && !(object.start && object.end))
      )
      .sort((a, b) => area(a) - area(b))
    return [...pathPoints, ...otherPoints, ...lines, ...areas]
  }

  pick(
    world: Pt,
    tolerance: number,
    previous?: string,
    allow: (object: Sem) => boolean = () => true
  ): Sem | undefined {
    const order = this.pickAll(world, tolerance, allow)
    if (!order.length) return undefined
    if (!previous) return order[0]
    const index = order.findIndex((object) => object.uid === previous)
    return order[(index + 1) % order.length]
  }

  getOverlappingAreas(uid: string, allow: (object: Sem) => boolean = () => true): Sem[] {
    const target = this.objects.find((o) => o.uid === uid)
    if (!target || !isAreaObject(target) || !target.min || !target.max) return []
    const tMin = target.min
    const tMax = target.max
    const overlaps = this.objects.filter((o) => {
      if (o.readonly || !allow(o) || !isAreaObject(o) || !o.min || !o.max) return false
      return (
        o.min.x <= tMax.x &&
        o.max.x >= tMin.x &&
        o.min.y <= tMax.y &&
        o.max.y >= tMin.y
      )
    })
    return overlaps.sort((a, b) => area(a) - area(b))
  }

  pickPathPoint(world: Pt, tolerance: number): Sem | undefined {
    let best: Sem | undefined
    let bestDist = Infinity
    for (const object of this.objects) {
      if (object.kind !== 'path' || !object.position) continue
      const d = dist(object.position, world)
      if (d <= tolerance && d < bestDist) {
        best = object
        bestDist = d
      }
    }
    return best
  }

  toMap() {
    return {
      map: serializeUmcl(this.sourceMap, this.points, this.objects, this.resolution),
      map2dFromLocalization: { ...this.transform }
    }
  }

  hasZones() {
    return this.objects.some(
      (object) => object.kind === 'zone' || object.kind === 'safety-area' || object.kind === 'raw'
    )
  }

  private pushCommand(command: Command) {
    if (this.undoStack.length < this.savedDepth) this.savedDepth = -1
    this.undoStack.push(command)
    if (this.undoStack.length > MAX_UNDO_DEPTH) {
      const overflow = this.undoStack.length - MAX_UNDO_DEPTH
      this.undoStack.splice(0, overflow)
      this.savedDepth = this.savedDepth >= overflow ? this.savedDepth - overflow : -1
    }
    this.redoStack = []
    this.syncDirty()
  }

  private nextUid() {
    this.uid += 1
    return `new-${this.uid}`
  }

  private pushPoints(next: Pt[]) {
    const before = this.points
    this.points = next
    this.invalidateSpatial()
    this.pushCommand({
      kind: 'points',
      undo: () => {
        this.points = before
        this.invalidateSpatial()
      },
      redo: () => {
        this.points = next
        this.invalidateSpatial()
      }
    })
  }

  private pushObjects(after: Sem[]) {
    const before = cloneObjects(this.objects)
    const afterCopy = cloneObjects(after)
    this.objects = afterCopy
    this.pushCommand({ kind: 'objects', before, after: afterCopy })
  }

  private applyTransform(delta: Rigid, after: Rigid) {
    const undoPoints = this.points.map((point) => ({ ...point }))
    const beforeObjects = cloneObjects(this.objects)
    const before = { ...this.transform }
    this.points = this.points.map((point) => applyRigid(point, delta))
    this.objects = this.objects.map((object) => transformObject(object, delta))
    this.transform = after
    this.invalidateSpatial()
    const redoPoints = this.points.map((point) => ({ ...point }))
    const afterObjects = cloneObjects(this.objects)
    this.pushCommand({
      kind: 'points',
      undo: () => {
        this.points = undoPoints
        this.objects = beforeObjects
        this.transform = before
        this.invalidateSpatial()
      },
      redo: () => {
        this.points = redoPoints
        this.objects = afterObjects
        this.transform = after
        this.invalidateSpatial()
      }
    })
  }

  private apply(command: Command, forward: boolean) {
    if (command.kind === 'points') {
      if (forward) command.redo()
      else command.undo()
      return
    }
    if (command.kind === 'objects') {
      this.objects = cloneObjects(forward ? command.after : command.before)
      return
    }
    this.points = (forward ? command.redoPoints : command.undoPoints).map((point) => ({ ...point }))
    this.transform = forward ? { ...command.after } : { ...command.before }
    this.invalidateSpatial()
  }
}

export function createObject(group: string, uid: string, center: Pt): Sem {
  const source: Record<string, unknown> = {}
  if (group === 'FeatureLine') {
    return { uid, group, name: '', kind: 'feature-line', start: center, end: { x: center.x + 1000, y: center.y }, source }
  }
  if (group === 'ForbiddenLine') {
    return {
      uid,
      group,
      name: '',
      kind: 'safety-area',
      readonly: false,
      modified: true,
      start: center,
      end: { x: center.x + 1000, y: center.y },
      position: { x: center.x + 500, y: center.y },
      yaw: 0,
      source
    }
  }
  if (isEditableSafetyAreaGroup(group)) {
    const defaultAreaParams = createDefaultAreaParams(group)
    return {
      uid,
      group,
      name: '',
      kind: 'safety-area',
      readonly: false,
      modified: true,
      min: { x: center.x - 1000, y: center.y - 1000 },
      max: { x: center.x + 1000, y: center.y + 1000 },
      position: center,
      yaw: 0,
      ...(group === 'VelLimitArea' ? { vel: 500 } : {}),
      ...(defaultAreaParams ? { areaParams: defaultAreaParams } : {}),
      source
    }
  }
  if (group === 'Reflector') return { uid, group, name: '', kind: 'reflector', position: center, yaw: 0, source: { type: 0 } }
  if (group === 'Pole') return { uid, group, name: '', kind: 'pole', position: center, yaw: 0, source: { type: 2 } }
  if (group === 'QrCode') return { uid, group, name: '', kind: 'qr-code', position: center, yaw: 0, source: { type: 3 } }
  if (group === 'Dock') return { uid, group, name: '', kind: 'dock', position: center, yaw: 0, source }
  if (group === 'ChargingPoint') return { uid, group, name: '', kind: 'charge', position: center, yaw: 0, source }
  if (group === 'GoalWithHeading') return { uid, group, name: '', kind: 'goal', position: center, yaw: 0, source }
  if (group === 'PathPoint') return { uid, group, name: '', kind: 'path', position: center, yaw: 0, liftWarehouse: false, connections: [], source }
  return {
    uid,
    group,
    name: '',
    kind: 'zone',
    min: { x: center.x - 1000, y: center.y - 1000 },
    max: { x: center.x + 1000, y: center.y + 1000 },
    yaw: 0,
    source
  }
}

export function objectCenter(object: Sem): Pt {
  if (object.start && object.end) return { x: (object.start.x + object.end.x) / 2, y: (object.start.y + object.end.y) / 2 }
  if (object.polygon && object.polygon.length >= 3) {
    let sx = 0
    let sy = 0
    for (const p of object.polygon) {
      sx += p.x
      sy += p.y
    }
    return { x: sx / object.polygon.length, y: sy / object.polygon.length }
  }
  if (object.min && object.max) return { x: (object.min.x + object.max.x) / 2, y: (object.min.y + object.max.y) / 2 }
  if (object.position) return object.position
  return { x: 0, y: 0 }
}

export const ALL_ADD_GROUPS = [...PLACE_GROUPS, ...FEATURE_GROUPS, ...ZONE_GROUPS]
export const ALL_AREA_GROUPS = [...EDITABLE_SAFETY_AREA_GROUPS, ...ZONE_GROUPS]

export function isBezierConn(conn: Conn): boolean {
  return (
    Number(conn.type) === 1 &&
    ((Number(conn.x1) || 0) !== 0 ||
      (Number(conn.y1) || 0) !== 0 ||
      (Number(conn.x2) || 0) !== 0 ||
      (Number(conn.y2) || 0) !== 0)
  )
}

export function computeDefaultBezierControls(
  fromPos: Pt,
  toPos: Pt,
  bendSign: 1 | -1 = 1
): BezierControls {
  const dx = toPos.x - fromPos.x
  const dy = toPos.y - fromPos.y
  const len = Math.hypot(dx, dy)
  const nx = len > 1 ? -dy / len : 0
  const ny = len > 1 ? dx / len : 1
  const h = Math.max(250, Math.min(2500, len * 0.25)) * bendSign
  return {
    x1: Math.round(dx * 0.33 + nx * h),
    y1: Math.round(dy * 0.33 + ny * h),
    x2: Math.round(dx * 0.67 + nx * h),
    y2: Math.round(dy * 0.67 + ny * h)
  }
}

export function mirrorBezierControls(
  fromPos: Pt,
  toPos: Pt,
  ctrl: BezierControls
): BezierControls {
  return {
    x1: Math.round(fromPos.x + ctrl.x2 - toPos.x),
    y1: Math.round(fromPos.y + ctrl.y2 - toPos.y),
    x2: Math.round(fromPos.x + ctrl.x1 - toPos.x),
    y2: Math.round(fromPos.y + ctrl.y1 - toPos.y)
  }
}

export function snapPointToTangentRay<T extends TangentRay>(
  raw: Pt,
  rays: T[],
  tolWorld: number,
  maxAngleDeg = 12
): { pt: Pt; ray: T; index: number } | null {
  let best: { pt: Pt; ray: T; index: number; perp: number } | null = null
  for (let i = 0; i < rays.length; i += 1) {
    const ray = rays[i]
    const vx = raw.x - ray.anchor.x
    const vy = raw.y - ray.anchor.y
    const t = vx * ray.dir.x + vy * ray.dir.y
    if (t < 50) continue
    if (ray.maxT !== undefined && t > ray.maxT) continue
    const perp = Math.abs(vx * -ray.dir.y + vy * ray.dir.x)
    if (perp > tolWorld) continue
    const refLen = ray.maxT !== undefined ? Math.min(t, ray.maxT + 50 - t) : t
    const angDeg = (Math.atan2(perp, Math.max(1, refLen)) * 180) / Math.PI
    if (angDeg > maxAngleDeg) continue
    if (!best || perp < best.perp) {
      best = {
        pt: {
          x: Math.round(ray.anchor.x + t * ray.dir.x),
          y: Math.round(ray.anchor.y + t * ray.dir.y)
        },
        ray,
        index: i,
        perp
      }
    }
  }
  return best ? { pt: best.pt, ray: best.ray, index: best.index } : null
}

function syncBezierControlsForMovedPathPoint(
  objects: Sem[],
  movedUid: string,
  movedName: string,
  dx: number,
  dy: number,
  roundInt = false
) {
  const fmt = (v: number) => (roundInt ? Math.round(v) : v)
  for (const obj of objects) {
    if (obj.kind !== 'path' || !obj.connections?.length) continue
    if (obj.uid === movedUid) {
      for (const conn of obj.connections) {
        if (!isBezierConn(conn)) continue
        conn.x2 = fmt((Number(conn.x2) || 0) - dx)
        conn.y2 = fmt((Number(conn.y2) || 0) - dy)
      }
    } else if (movedName) {
      for (const conn of obj.connections) {
        if (conn.name !== movedName || !isBezierConn(conn)) continue
        conn.x2 = fmt((Number(conn.x2) || 0) + dx)
        conn.y2 = fmt((Number(conn.y2) || 0) + dy)
      }
    }
  }
}

function listStraightNeighbors(objects: Sem[], nodeUid: string, excludeUid?: string): Sem[] {
  const node = objects.find((o) => o.uid === nodeUid && o.kind === 'path')
  if (!node?.position) return []
  const byName = new Map<string, Sem>()
  for (const o of objects) {
    if (o.kind === 'path' && o.name && o.position) byName.set(o.name, o)
  }
  const seen = new Set<string>()
  const result: Sem[] = []
  const tryAdd = (other: Sem | undefined) => {
    if (!other || !other.position || other.uid === nodeUid || other.uid === excludeUid || seen.has(other.uid)) {
      return
    }
    const fwd = (node.connections || []).find((c) => c.name === other.name)
    const rev = (other.connections || []).find((c) => c.name === node.name)
    if (!fwd && !rev) return
    if ((fwd && isBezierConn(fwd)) || (rev && isBezierConn(rev))) return
    seen.add(other.uid)
    result.push(other)
  }
  for (const conn of node.connections || []) {
    tryAdd(byName.get(conn.name))
  }
  if (node.name) {
    for (const o of objects) {
      if (o.kind === 'path' && o.uid !== nodeUid && (o.connections || []).some((c) => c.name === node.name)) {
        tryAdd(o)
      }
    }
  }
  return result
}

function listBezierNeighbors(
  objects: Sem[],
  nodeUid: string,
  excludeUid?: string
): Array<{ other: Sem; handleWorld: Pt; exitDir: Pt }> {
  const node = objects.find((o) => o.uid === nodeUid && o.kind === 'path')
  if (!node?.position) return []
  const nodePos = node.position
  const byName = new Map<string, Sem>()
  for (const o of objects) {
    if (o.kind === 'path' && o.name && o.position) byName.set(o.name, o)
  }
  const seen = new Set<string>()
  const result: Array<{ other: Sem; handleWorld: Pt; exitDir: Pt }> = []

  const tryAdd = (other: Sem | undefined) => {
    if (!other || !other.position || other.uid === nodeUid || other.uid === excludeUid || seen.has(other.uid)) {
      return
    }
    const fwd = (node.connections || []).find((c) => c.name === other.name && isBezierConn(c))
    const rev = (other.connections || []).find((c) => c.name === node.name && isBezierConn(c))
    if (!fwd && !rev) return
    seen.add(other.uid)
    let handleWorld: Pt
    let fallbackHandle: Pt
    if (fwd) {
      handleWorld = { x: nodePos.x + (Number(fwd.x1) || 0), y: nodePos.y + (Number(fwd.y1) || 0) }
      fallbackHandle = { x: nodePos.x + (Number(fwd.x2) || 0), y: nodePos.y + (Number(fwd.y2) || 0) }
    } else {
      handleWorld = { x: other.position.x + (Number(rev!.x2) || 0), y: other.position.y + (Number(rev!.y2) || 0) }
      fallbackHandle = { x: other.position.x + (Number(rev!.x1) || 0), y: other.position.y + (Number(rev!.y1) || 0) }
    }
    const exitDir =
      unitVec({ x: nodePos.x - handleWorld.x, y: nodePos.y - handleWorld.y }) ||
      unitVec({ x: nodePos.x - fallbackHandle.x, y: nodePos.y - fallbackHandle.y }) ||
      unitVec({ x: nodePos.x - other.position.x, y: nodePos.y - other.position.y })
    if (!exitDir) return
    result.push({ other, handleWorld, exitDir })
  }

  for (const conn of node.connections || []) {
    if (isBezierConn(conn)) tryAdd(byName.get(conn.name))
  }
  if (node.name) {
    for (const o of objects) {
      if (o.kind === 'path' && o.uid !== nodeUid && (o.connections || []).some((c) => c.name === node.name && isBezierConn(c))) {
        tryAdd(o)
      }
    }
  }
  return result
}

function unitVec(v: Pt): Pt | null {
  const len = Math.hypot(v.x, v.y)
  if (!Number.isFinite(len) || len < 1e-6) return null
  return { x: v.x / len, y: v.y / len }
}

function clampNum(val: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, val))
}

function vecAngleDeg(a: Pt, b: Pt): number {
  const dot = clampNum(a.x * b.x + a.y * b.y, -1, 1)
  return (Math.acos(dot) * 180) / Math.PI
}

export function sampleCubicBezier(a: Pt, c1: Pt, c2: Pt, b: Pt, steps = 20): Pt[] {
  const out: Pt[] = []
  for (let i = 0; i <= steps; i += 1) {
    const t = i / steps
    const u = 1 - t
    const u2 = u * u
    const u3 = u2 * u
    const t2 = t * t
    const t3 = t2 * t
    out.push({
      x: u3 * a.x + 3 * u2 * t * c1.x + 3 * u * t2 * c2.x + t3 * b.x,
      y: u3 * a.y + 3 * u2 * t * c1.y + 3 * u * t2 * c2.y + t3 * b.y
    })
  }
  return out
}

export function syncPolygonBounds(object: Sem) {
  if (!object.polygon || object.polygon.length < 3) return
  const b = computePointsBounds(object.polygon)
  object.min = b.min
  object.max = b.max
  object.position = { x: (b.min.x + b.max.x) / 2, y: (b.min.y + b.max.y) / 2 }
}

function replacePostureDir(raw: string | undefined, dir: 'F' | 'B' | 'O'): string {
  const trimmed = (raw || '').trim()
  if (trimmed && trimmed.includes(':')) {
    return `${trimmed.slice(0, trimmed.lastIndexOf(':') + 1)}${dir}`
  }
  return `::${dir}`
}

function computePointsBounds(pts: Pt[]): { min: Pt; max: Pt } {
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
  return { min: { x: minX, y: minY }, max: { x: maxX, y: maxY } }
}

function pointInPolygon(pt: Pt, poly: Pt[]): boolean {
  let inside = false
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const xi = poly[i].x
    const yi = poly[i].y
    const xj = poly[j].x
    const yj = poly[j].y
    const intersect =
      yi > pt.y !== yj > pt.y &&
      pt.x < ((xj - xi) * (pt.y - yi)) / (yj - yi || 1e-9) + xi
    if (intersect) inside = !inside
  }
  return inside
}

export function normalizeAngleDeg(deg: number): number {
  if (!Number.isFinite(deg)) return 0
  let normalized = ((deg + 180) % 360 + 360) % 360 - 180
  if (normalized <= -180 + 1e-9) normalized = 180
  if (Math.abs(normalized) < 1e-9) normalized = 0
  return normalized
}

export function isQuarterAngleDeg(deg: number): boolean {
  if (!Number.isFinite(deg)) return false
  const turns = deg / 90
  return Math.abs(turns - Math.round(turns)) <= 1e-4
}

export function pivotTransformToOriginRigid(
  txMm: number,
  tyMm: number,
  yawDeg: number,
  pivot: Pt
): Rigid {
  const yawRad = (yawDeg * Math.PI) / 180
  const cos = Math.cos(yawRad)
  const sin = Math.sin(yawRad)
  const rotPx = pivot.x * cos - pivot.y * sin
  const rotPy = pivot.x * sin + pivot.y * cos
  return {
    txMm: pivot.x - rotPx + txMm,
    tyMm: pivot.y - rotPy + tyMm,
    yawRad
  }
}

export function originRigidToPivotTransform(
  rigid: Rigid,
  pivot: Pt
): { txMm: number; tyMm: number; yawDeg: number } {
  const cos = Math.cos(rigid.yawRad)
  const sin = Math.sin(rigid.yawRad)
  const rotPx = pivot.x * cos - pivot.y * sin
  const rotPy = pivot.x * sin + pivot.y * cos
  return {
    txMm: rigid.txMm - (pivot.x - rotPx),
    tyMm: rigid.tyMm - (pivot.y - rotPy),
    yawDeg: normalizeAngleDeg((rigid.yawRad * 180) / Math.PI)
  }
}

export function computeLineStraightenDeltaDeg(start: Pt, end: Pt): number {
  const dx = end.x - start.x
  const dy = end.y - start.y
  if (Math.hypot(dx, dy) < 1e-6) return 0
  const lineAngle = (Math.atan2(dy, dx) * 180) / Math.PI
  const nearestAxis = Math.round(lineAngle / 90) * 90
  return normalizeAngleDeg(nearestAxis - lineAngle)
}

export function applyRigidPoint(point: Pt, rigid: Rigid): Pt {
  return applyRigid(point, rigid)
}

export function rotatePoint(point: Pt, yawRad: number): Pt {
  return rotate(point, yawRad)
}

export function computeHullBounds(hull: Pt[], rigid?: Rigid): MapBounds | null {
  if (!hull.length) return null
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity
  for (let i = 0; i < hull.length; i += 1) {
    const p = rigid ? applyRigid(hull[i], rigid) : hull[i]
    if (p.x < minX) minX = p.x
    if (p.x > maxX) maxX = p.x
    if (p.y < minY) minY = p.y
    if (p.y > maxY) maxY = p.y
  }
  if (!Number.isFinite(minX)) return null
  return {
    minX,
    maxX,
    minY,
    maxY,
    center: { x: (minX + maxX) / 2, y: (minY + maxY) / 2 }
  }
}

function collectObjectVertices(objects: Sem[]): Pt[] {
  const pts: Pt[] = []
  for (let i = 0; i < objects.length; i += 1) {
    const obj = objects[i]
    if (obj.kind === 'raw') continue
    if (obj.position) pts.push(obj.position)
    if (obj.start) pts.push(obj.start)
    if (obj.end) pts.push(obj.end)
    if (obj.polygon && obj.polygon.length) {
      for (let j = 0; j < obj.polygon.length; j += 1) pts.push(obj.polygon[j])
    } else if (obj.min && obj.max) {
      pts.push(
        obj.min,
        { x: obj.min.x, y: obj.max.y },
        { x: obj.max.x, y: obj.min.y },
        obj.max
      )
    }
  }
  return pts
}

function computeContentBounds(points: Pt[], objects: Sem[]): MapBounds | null {
  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity
  for (let i = 0; i < points.length; i += 1) {
    const p = points[i]
    if (p.x < minX) minX = p.x
    if (p.x > maxX) maxX = p.x
    if (p.y < minY) minY = p.y
    if (p.y > maxY) maxY = p.y
  }
  const objPts = collectObjectVertices(objects)
  for (let i = 0; i < objPts.length; i += 1) {
    const p = objPts[i]
    if (p.x < minX) minX = p.x
    if (p.x > maxX) maxX = p.x
    if (p.y < minY) minY = p.y
    if (p.y > maxY) maxY = p.y
  }
  if (!Number.isFinite(minX)) return null
  return {
    minX,
    maxX,
    minY,
    maxY,
    center: { x: (minX + maxX) / 2, y: (minY + maxY) / 2 }
  }
}

function computeContentHull(points: Pt[], objects: Sem[]): Pt[] {
  // 按整数 X 分桶取上下极点，把 28 万点压缩到最多几千个边界点再求凸包，耗时仅数毫秒且旋转包围盒 100% 精确
  const extrema = new Map<number, { minP: Pt; maxP: Pt }>()
  for (let i = 0; i < points.length; i += 1) {
    const p = points[i]
    const kx = Math.round(p.x)
    const cur = extrema.get(kx)
    if (!cur) {
      extrema.set(kx, { minP: p, maxP: p })
    } else {
      if (p.y < cur.minP.y) cur.minP = p
      if (p.y > cur.maxP.y) cur.maxP = p
    }
  }
  const candidates: Pt[] = []
  for (const { minP, maxP } of extrema.values()) {
    candidates.push(minP)
    if (maxP !== minP) candidates.push(maxP)
  }
  const objPts = collectObjectVertices(objects)
  for (let i = 0; i < objPts.length; i += 1) candidates.push(objPts[i])
  if (candidates.length <= 2) return candidates
  return convexHull(candidates)
}

function bucketKey(x: number, y: number): string {
  return `${Math.floor(x / GRID_CELL_MM)}:${Math.floor(y / GRID_CELL_MM)}`
}

function cloneObjects(objects: Sem[]): Sem[] {
  return objects.map((object) => ({
    ...object,
    start: object.start ? { ...object.start } : undefined,
    end: object.end ? { ...object.end } : undefined,
    position: object.position ? { ...object.position } : undefined,
    min: object.min ? { ...object.min } : undefined,
    max: object.max ? { ...object.max } : undefined,
    polygon: object.polygon?.map((pt) => ({ ...pt })),
    areaParams: object.areaParams ? { ...object.areaParams } : undefined,
    connections: object.connections?.map((conn) => ({
      ...conn,
      extra: conn.extra ? JSON.parse(JSON.stringify(conn.extra)) : undefined
    }))
  }))
}

function applyRigid(point: Pt, rigid: Rigid): Pt {
  const rotated = rotate(point, rigid.yawRad)
  return { x: rotated.x + rigid.txMm, y: rotated.y + rigid.tyMm }
}

function rotate(point: Pt, yaw: number): Pt {
  const cos = Math.cos(yaw)
  const sin = Math.sin(yaw)
  return { x: point.x * cos - point.y * sin, y: point.x * sin + point.y * cos }
}

function transformObject(object: Sem, rigid: Rigid): Sem {
  if (object.kind === 'raw') return object
  const next: Sem = { ...object }
  if (next.kind === 'safety-area') {
    next.transformed = true
  }
  if (next.position) next.position = applyRigid(next.position, rigid)
  if (next.start) next.start = applyRigid(next.start, rigid)
  if (next.end) next.end = applyRigid(next.end, rigid)
  if (next.polygon && next.polygon.length >= 2) {
    next.polygon = next.polygon.map((pt) => applyRigid(pt, rigid))
    let minX = Infinity
    let minY = Infinity
    let maxX = -Infinity
    let maxY = -Infinity
    for (const pt of next.polygon) {
      if (pt.x < minX) minX = pt.x
      if (pt.x > maxX) maxX = pt.x
      if (pt.y < minY) minY = pt.y
      if (pt.y > maxY) maxY = pt.y
    }
    next.min = { x: minX, y: minY }
    next.max = { x: maxX, y: maxY }
  } else if (next.min && next.max) {
    const corners = [
      applyRigid(next.min, rigid),
      applyRigid({ x: next.min.x, y: next.max.y }, rigid),
      applyRigid({ x: next.max.x, y: next.min.y }, rigid),
      applyRigid(next.max, rigid)
    ]
    next.min = {
      x: Math.min(corners[0].x, corners[1].x, corners[2].x, corners[3].x),
      y: Math.min(corners[0].y, corners[1].y, corners[2].y, corners[3].y)
    }
    next.max = {
      x: Math.max(corners[0].x, corners[1].x, corners[2].x, corners[3].x),
      y: Math.max(corners[0].y, corners[1].y, corners[2].y, corners[3].y)
    }
  }
  if (next.kind === 'path' && next.connections?.length && Math.abs(rigid.yawRad) > 1e-9) {
    next.connections = next.connections.map((conn) => {
      if (Number(conn.type) !== 1) return conn
      const c1 = rotate({ x: Number(conn.x1) || 0, y: Number(conn.y1) || 0 }, rigid.yawRad)
      const c2 = rotate({ x: Number(conn.x2) || 0, y: Number(conn.y2) || 0 }, rigid.yawRad)
      return {
        ...conn,
        x1: Math.round(c1.x),
        y1: Math.round(c1.y),
        x2: Math.round(c2.x),
        y2: Math.round(c2.y)
      }
    })
  }
  if (next.yaw !== undefined) {
    next.yaw = Math.round((next.yaw + (rigid.yawRad * 180) / Math.PI) * 100) / 100
  }
  return next
}

function compose(next: Rigid, previous: Rigid): Rigid {
  const cos = Math.cos(next.yawRad)
  const sin = Math.sin(next.yawRad)
  return {
    txMm: previous.txMm * cos - previous.tyMm * sin + next.txMm,
    tyMm: previous.txMm * sin + previous.tyMm * cos + next.tyMm,
    yawRad: previous.yawRad + next.yawRad
  }
}

function quarter(delta: number) {
  const turns = delta / (Math.PI / 2)
  return Math.abs(turns - Math.round(turns)) <= 1e-6
}

function validRadius(radius: number) {
  return Number.isFinite(radius) && radius > 0 && radius <= MAX_RADIUS_MM
}

function dist(a: Pt, b: Pt) {
  return Math.hypot(a.x - b.x, a.y - b.y)
}

function distToSegmentSq(point: Pt, start: Pt, end: Pt): number {
  const dx = end.x - start.x
  const dy = end.y - start.y
  const len2 = dx * dx + dy * dy
  if (len2 === 0) {
    const px = point.x - start.x
    const py = point.y - start.y
    return px * px + py * py
  }
  const t = Math.max(0, Math.min(1, ((point.x - start.x) * dx + (point.y - start.y) * dy) / len2))
  const px = point.x - (start.x + dx * t)
  const py = point.y - (start.y + dy * t)
  return px * px + py * py
}

function key(point: Pt) {
  return `${Math.round(point.x)}:${Math.round(point.y)}`
}

function snap(point: Pt, resolution: number): Pt {
  return {
    x: Math.round(point.x / resolution) * resolution,
    y: Math.round(point.y / resolution) * resolution
  }
}

function rasterPath(path: Pt[], radius: number, resolution: number): Pt[] {
  const unique = new Map<string, Pt>()
  for (let index = 0; index < path.length; index += 1) {
    stampDisk(unique, path[index], radius, resolution)
    if (index > 0) stampLine(unique, path[index - 1], path[index], radius, resolution)
  }
  return Array.from(unique.values())
}

function rasterLine(start: Pt, end: Pt, radius: number, resolution: number): Pt[] {
  const unique = new Map<string, Pt>()
  stampLine(unique, start, end, radius, resolution)
  return Array.from(unique.values())
}

function stampLine(target: Map<string, Pt>, start: Pt, end: Pt, radius: number, resolution: number) {
  const length = Math.max(dist(start, end), 1)
  const steps = Math.ceil(length / resolution)
  for (let step = 0; step <= steps; step += 1) {
    const t = step / steps
    stampDisk(
      target,
      { x: start.x + (end.x - start.x) * t, y: start.y + (end.y - start.y) * t },
      radius,
      resolution
    )
  }
}

function stampDisk(target: Map<string, Pt>, center: Pt, radius: number, resolution: number) {
  const reach = Math.ceil(radius / resolution)
  const origin = snap(center, resolution)
  const r2 = radius * radius
  for (let ix = -reach; ix <= reach; ix += 1) {
    for (let iy = -reach; iy <= reach; iy += 1) {
      const x = origin.x + ix * resolution
      const y = origin.y + iy * resolution
      const dx = x - center.x
      const dy = y - center.y
      if (dx * dx + dy * dy <= r2) {
        const id = `${Math.round(x)}:${Math.round(y)}`
        if (!target.has(id)) target.set(id, { x, y })
      }
    }
  }
}

function pathLength(path: Pt[]) {
  let total = 0
  for (let index = 1; index < path.length; index += 1) total += dist(path[index - 1], path[index])
  return total
}

function nearObject(object: Sem, world: Pt, tolerance: number) {
  if ((object.kind === 'feature-line' || object.kind === 'safety-area') && object.start && object.end) {
    return Math.sqrt(distToSegmentSq(world, object.start, object.end)) <= tolerance
  }
  if (object.kind === 'safety-area' && object.polygon && object.polygon.length >= 3) {
    if (pointInPolygon(world, object.polygon)) return true
    for (let i = 0; i < object.polygon.length; i += 1) {
      const a = object.polygon[i]
      const b = object.polygon[(i + 1) % object.polygon.length]
      if (Math.sqrt(distToSegmentSq(world, a, b)) <= tolerance) return true
    }
    return false
  }
  if ((object.kind === 'zone' || object.kind === 'safety-area') && object.min && object.max) {
    const pad = tolerance * 0.4
    return (
      world.x >= object.min.x - pad &&
      world.x <= object.max.x + pad &&
      world.y >= object.min.y - pad &&
      world.y <= object.max.y + pad
    )
  }
  if (object.position) return dist(object.position, world) <= tolerance
  return false
}

function isAreaObject(object: Sem): boolean {
  return (
    object.kind === 'zone' ||
    (object.kind === 'safety-area' && !(object.start && object.end) && !!object.min && !!object.max)
  )
}

function area(object: Sem) {
  if (!object.min || !object.max) return Infinity
  return Math.abs(object.max.x - object.min.x) * Math.abs(object.max.y - object.min.y)
}

function estimateDominantWallYaw(points: Pt[], resMm: number): number | null {
  const n = points.length
  if (n < 20) return null

  const res = Math.max(10, Number(resMm) || 50)
  // 150mm 空间体素去重（保留原始精确坐标），统一稠密 2D 图与稀疏 3D 图的墙面点密度
  const voxSize = Math.max(150, res * 3)
  const vox = new Map<string, Pt>()
  for (let i = 0; i < n; i += 1) {
    const p = points[i]
    const vk = `${Math.floor(p.x / voxSize)}:${Math.floor(p.y / voxSize)}`
    if (!vox.has(vk)) vox.set(vk, p)
  }
  let sample = Array.from(vox.values())
  const maxSample = 8000
  if (sample.length > maxSample) {
    const stride = Math.ceil(sample.length / maxSample)
    const strided: Pt[] = []
    for (let i = 0; i < sample.length; i += stride) strided.push(sample[i])
    sample = strided
  }

  // 墙面尺度基线 [400mm, 1500mm]：跨越 50mm 格点阶梯量化与稀疏 3D 墙体断档
  const dMin = Math.max(400, res * 8)
  const dMax = Math.max(1500, dMin * 3.5)
  const dMin2 = dMin * dMin
  const dMax2 = dMax * dMax
  const cell = dMax

  const rawBuckets = new Map<string, Pt[]>()
  const rawCoords: Array<[number, number, string]> = []
  for (let i = 0; i < sample.length; i += 1) {
    const p = sample[i]
    const bx = Math.floor(p.x / cell)
    const by = Math.floor(p.y / cell)
    const bk = `${bx}:${by}`
    let arr = rawBuckets.get(bk)
    if (!arr) {
      arr = []
      rawBuckets.set(bk, arr)
      rawCoords.push([bx, by, bk])
    }
    arr.push(p)
  }

  const capped = new Map<string, Pt[]>()
  for (const [bk, arr] of rawBuckets.entries()) {
    if (arr.length <= 24) {
      capped.set(bk, arr)
    } else {
      const step = Math.ceil(arr.length / 24)
      const sub: Pt[] = []
      for (let i = 0; i < arr.length; i += step) sub.push(arr[i])
      capped.set(bk, sub)
    }
  }

  const bins = 180 // 0.5°/bin over [0°, 90°)
  const halfPi = Math.PI / 2
  const hist = new Float64Array(bins)
  const cos4 = new Float64Array(bins)
  const sin4 = new Float64Array(bins)
  let totalWeight = 0
  let totalVotes = 0

  for (let bi = 0; bi < rawCoords.length; bi += 1) {
    const [bx, by, bk] = rawCoords[bi]
    const bpts = capped.get(bk)!
    const neighbors: Pt[] = []
    for (let dxc = -1; dxc <= 1; dxc += 1) {
      for (let dyc = -1; dyc <= 1; dyc += 1) {
        const nb = capped.get(`${bx + dxc}:${by + dyc}`)
        if (nb) {
          for (let k = 0; k < nb.length; k += 1) neighbors.push(nb[k])
        }
      }
    }
    for (let i = 0; i < bpts.length; i += 1) {
      const p1 = bpts[i]
      for (let j = 0; j < neighbors.length; j += 1) {
        const p2 = neighbors[j]
        const dx = p2.x - p1.x
        const dy = p2.y - p1.y
        const d2 = dx * dx + dy * dy
        if (d2 < dMin2 || d2 > dMax2) continue
        const w = Math.sqrt(d2)
        const theta = Math.atan2(dy, dx)
        const modTheta = ((theta % halfPi) + halfPi) % halfPi
        const bin = Math.floor((modTheta / halfPi) * bins) % bins
        hist[bin] += w
        cos4[bin] += w * Math.cos(4 * theta)
        sin4[bin] += w * Math.sin(4 * theta)
        totalWeight += w
        totalVotes += 1
      }
    }
  }

  if (totalVotes < 40 || totalWeight <= 0) return null

  let bestBin = 0
  let bestSmooth = -1
  for (let i = 0; i < bins; i += 1) {
    const s =
      hist[(i - 2 + bins) % bins] +
      2 * hist[(i - 1 + bins) % bins] +
      3 * hist[i] +
      2 * hist[(i + 1) % bins] +
      hist[(i + 2) % bins]
    if (s > bestSmooth) {
      bestSmooth = s
      bestBin = i
    }
  }

  let nearWeight = 0
  for (let offset = -10; offset <= 10; offset += 1) {
    nearWeight += hist[(bestBin + offset + bins) % bins]
  }
  let sumC4 = 0
  let sumS4 = 0
  for (let offset = -6; offset <= 6; offset += 1) {
    const idx = (bestBin + offset + bins) % bins
    sumC4 += cos4[idx]
    sumS4 += sin4[idx]
  }

  if (nearWeight / totalWeight < 0.20 || (Math.abs(sumC4) < 1e-9 && Math.abs(sumS4) < 1e-9)) {
    return null
  }

  const wallRad = (((Math.atan2(sumS4, sumC4) / 4) % halfPi) + halfPi) % halfPi
  let yaw = wallRad <= Math.PI / 4 ? -wallRad : halfPi - wallRad

  const cy = Math.cos(yaw)
  const sy = Math.sin(yaw)
  const rxs = new Float64Array(sample.length)
  const rys = new Float64Array(sample.length)
  for (let i = 0; i < sample.length; i += 1) {
    const p = sample[i]
    rxs[i] = p.x * cy - p.y * sy
    rys[i] = p.x * sy + p.y * cy
  }
  rxs.sort()
  rys.sort()
  const q05 = Math.floor(sample.length * 0.05)
  const q95 = Math.max(q05, sample.length - 1 - q05)
  const spanX = rxs[q95] - rxs[q05]
  const spanY = rys[q95] - rys[q05]
  if (spanY > spanX * 1.02) {
    yaw = yaw <= 0 ? yaw + halfPi : yaw - halfPi
  }

  while (yaw <= -halfPi) yaw += Math.PI
  while (yaw > halfPi) yaw -= Math.PI
  if (Math.abs(yaw) < (0.6 * Math.PI) / 180) return 0
  return yaw
}

function estimateAlignYaw(points: Pt[], resMm: number) {
  const wallYaw = estimateDominantWallYaw(points, resMm)
  if (wallYaw !== null) return wallYaw
  return longSideYaw(points)
}

function longSideYaw(points: Pt[]) {
  if (points.length < 2) return 0
  const hull = convexHull(points)
  let bestArea = Infinity
  let bestAngle = 0
  let bestWidth = 0
  let bestHeight = 0
  for (let index = 0; index < hull.length; index += 1) {
    const current = hull[index]
    const next = hull[(index + 1) % hull.length]
    const angle = Math.atan2(next.y - current.y, next.x - current.x)
    let minX = Infinity
    let maxX = -Infinity
    let minY = Infinity
    let maxY = -Infinity
    for (let j = 0; j < hull.length; j += 1) {
      const r = rotate(hull[j], -angle)
      if (r.x < minX) minX = r.x
      if (r.x > maxX) maxX = r.x
      if (r.y < minY) minY = r.y
      if (r.y > maxY) maxY = r.y
    }
    const width = maxX - minX
    const height = maxY - minY
    if (width * height < bestArea) {
      bestArea = width * height
      bestAngle = angle
      bestWidth = width
      bestHeight = height
    }
  }
  const longSide = bestWidth >= bestHeight ? bestAngle : bestAngle + Math.PI / 2
  let yaw = -longSide
  while (yaw <= -Math.PI / 2) yaw += Math.PI
  while (yaw > Math.PI / 2) yaw -= Math.PI
  return yaw
}

function convexHull(points: Pt[]): Pt[] {
  const uniqueMap = new Map<string, Pt>()
  for (let i = 0; i < points.length; i += 1) {
    const p = points[i]
    const k = `${p.x},${p.y}`
    if (!uniqueMap.has(k)) uniqueMap.set(k, p)
  }
  const unique = [...uniqueMap.values()].sort((left, right) =>
    left.x === right.x ? left.y - right.y : left.x - right.x
  )
  if (unique.length <= 2) return unique
  const lower: Pt[] = []
  const upper: Pt[] = []
  for (const point of unique) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], point) <= 0) {
      lower.pop()
    }
    lower.push(point)
  }
  for (let index = unique.length - 1; index >= 0; index -= 1) {
    const point = unique[index]
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], point) <= 0) {
      upper.pop()
    }
    upper.push(point)
  }
  lower.pop()
  upper.pop()
  return [...lower, ...upper]
}

function cross(origin: Pt, left: Pt, right: Pt) {
  return (left.x - origin.x) * (right.y - origin.y) - (left.y - origin.y) * (right.x - origin.x)
}
