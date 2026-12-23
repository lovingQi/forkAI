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
      AvoidArea: 'AV',
      AvoidFixArea: 'AF',
      VelLimitArea: 'VL',
      LaserShrinkArea: 'LS',
      NoTaskArea: 'NT',
      Door: 'DR'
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

    const after = this.objects.map((object) => {
      if (object.uid === uid) {
        const merged: Sem = {
          ...object,
          ...patch,
          ...(patch.name !== undefined ? { name: nextName } : {})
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
      if (renamedPath && object.kind === 'path' && object.connections?.length) {
        let touched = false
        const conns = object.connections.map((c) => {
          if (c.name !== oldName) return c
          touched = true
          const posture =
            c.posture && c.posture.startsWith(`${oldName}:`)
              ? `${nextName}${c.posture.slice(oldName.length)}`
              : c.posture
          return { ...c, name: nextName, posture }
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

    const fwdCtrl = isCurve ? computeDefaultBezierControls(fromObj.position, toObj.position) : null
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
    const fwdCtrl = isCurve ? computeDefaultBezierControls(fromObj.position, toObj.position) : null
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
    } else if (patch.type === 1 || patch.resetCurve) {
      const def = computeDefaultBezierControls(a.position, b.position)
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

  pick(
    world: Pt,
    tolerance: number,
    previous?: string,
    allow: (object: Sem) => boolean = () => true
  ): Sem | undefined {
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
    const order = [...pathPoints, ...otherPoints, ...lines, ...areas]
    if (!order.length) return undefined
    if (!previous) return order[0]
    const index = order.findIndex((object) => object.uid === previous)
    return order[(index + 1) % order.length]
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
