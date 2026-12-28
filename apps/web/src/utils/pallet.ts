export interface PalletPose {
  x: number
  y: number
  th: number
}

export interface PalletPoint2D {
  x: number
  y: number
}

export interface PalletTimeSync {
  poseDiffMs: number
  maxAbsPoseDiffMs: number
  camAgeMs: number
  syncRejectCount: number
  syncOk: boolean
  thresholdMs: number
}

export interface PalletDetectSnapshot {
  version: number
  updatedMs: number
  active: boolean
  source: string
  stage: string
  frame: string
  sourceFrame: string
  filtered: boolean
  sampleCount: number
  needFrames: number
  palletWidth: number
  palletLength: number
  pose: PalletPose | null
  rawPose: PalletPose | null
  rawLocal: PalletPose | null
  rawSamples: PalletPose[]
  refLine: [PalletPoint2D, PalletPoint2D] | null
  timeSync: PalletTimeSync | null
}

export const DEFAULT_PALLET_WIDTH_MM = 1000
export const DEFAULT_PALLET_DEPTH_MM = 1200

const STAGE_LABELS: Record<string, string> = {
  Init: '初始化',
  NotInit: '未初始化',
  ForkPrevlift: '货叉预抬升',
  PalletObserve: '相机观察攒帧',
  PalletFocus: '前出对中调整',
  GotoForward: '对准预备点',
  ForkLift: '货叉高度对位',
  ForkExtend: '货叉伸出',
  PalletReach: '入叉逼近',
  FinalApproach: '最终入叉',
  ScanBarcode: '扫码中',
  PalletActive: '挡板压实',
  PalletReturn: '退回重测',
  Succeed: '已完成',
  Failed: '识别/取货失败',
  Stopped: '已中止'
}

export function formatPalletStage(stage: string, active: boolean): string {
  const base = STAGE_LABELS[stage] || stage || '未知'
  if (active) return base
  if (stage === 'Succeed' || stage === 'Failed' || stage === 'Stopped') {
    return `${base}（保留）`
  }
  return `${base}（保留）`
}

function parsePose(raw: any): PalletPose | null {
  if (!raw || typeof raw !== 'object') return null
  const x = Number(raw.x)
  const y = Number(raw.y)
  const th = Number(raw.th)
  if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(th)) return null
  return { x, y, th }
}

function parseTimeSync(raw: any): PalletTimeSync | null {
  if (!raw || typeof raw !== 'object') return null
  const poseDiffMs = Number(raw.pose_diff_ms ?? raw.poseDiffMs)
  const maxAbsPoseDiffMs = Number(raw.max_abs_pose_diff_ms ?? raw.maxAbsPoseDiffMs)
  const camAgeMs = Number(raw.cam_age_ms ?? raw.camAgeMs)
  if (!Number.isFinite(poseDiffMs)) return null
  const thresholdRaw = Number(raw.threshold_ms ?? raw.thresholdMs)
  const rejectRaw = Number(raw.sync_reject_count ?? raw.syncRejectCount)
  const syncOkRaw = raw.sync_ok ?? raw.syncOk
  return {
    poseDiffMs: Math.round(poseDiffMs),
    maxAbsPoseDiffMs: Number.isFinite(maxAbsPoseDiffMs) ? Math.round(maxAbsPoseDiffMs) : Math.abs(Math.round(poseDiffMs)),
    camAgeMs: Number.isFinite(camAgeMs) ? Math.round(camAgeMs) : 0,
    syncRejectCount: Number.isFinite(rejectRaw) && rejectRaw > 0 ? Math.round(rejectRaw) : 0,
    syncOk: syncOkRaw === undefined ? true : Boolean(syncOkRaw),
    thresholdMs: Number.isFinite(thresholdRaw) && thresholdRaw > 0 ? Math.round(thresholdRaw) : 300
  }
}

export function timeSyncSeverity(ts: PalletTimeSync | null | undefined): 'ok' | 'warn' | 'bad' {
  if (!ts) return 'ok'
  const limit = ts.thresholdMs > 0 ? ts.thresholdMs : 300
  if (!ts.syncOk || ts.syncRejectCount > 0 || Math.abs(ts.poseDiffMs) > limit) {
    return 'bad'
  }
  if (Math.abs(ts.poseDiffMs) > 50 || ts.maxAbsPoseDiffMs > 120 || ts.camAgeMs > 250) {
    return 'warn'
  }
  return 'ok'
}

export function formatSignedMs(ms: number): string {
  const n = Math.round(ms)
  return `${n >= 0 ? '+' : ''}${n}ms`
}

export function parsePalletDetect(raw: any): PalletDetectSnapshot | null {
  if (!raw || typeof raw !== 'object') return null
  const version = Number(raw.version)
  if (!Number.isFinite(version) || version <= 0) return null

  const pose = parsePose(raw.pose)
  const rawPose = parsePose(raw.raw_pose ?? raw.rawPose)
  const rawLocal = parsePose(raw.raw_local ?? raw.rawLocal)

  const rawSamplesIn = Array.isArray(raw.raw_samples ?? raw.rawSamples)
    ? (raw.raw_samples ?? raw.rawSamples)
    : []
  const rawSamples: PalletPose[] = []
  for (const item of rawSamplesIn) {
    const p = parsePose(item)
    if (p) rawSamples.push(p)
  }

  let refLine: [PalletPoint2D, PalletPoint2D] | null = null
  const rl = raw.ref_line ?? raw.refLine
  if (Array.isArray(rl) && rl.length >= 2) {
    const x1 = Number(rl[0]?.x)
    const y1 = Number(rl[0]?.y)
    const x2 = Number(rl[1]?.x)
    const y2 = Number(rl[1]?.y)
    if (Number.isFinite(x1) && Number.isFinite(y1) && Number.isFinite(x2) && Number.isFinite(y2)) {
      refLine = [
        { x: x1, y: y1 },
        { x: x2, y: y2 }
      ]
    }
  }

  const w = Number(raw.pallet_width ?? raw.palletWidth)
  const l = Number(raw.pallet_length ?? raw.palletLength)
  const timeSync = parseTimeSync(raw.time_sync ?? raw.timeSync)
  return {
    version,
    updatedMs: Number(raw.updated_ms ?? raw.updatedMs) || 0,
    active: Boolean(raw.active),
    source: String(raw.source || 'get_pallet'),
    stage: String(raw.stage || ''),
    frame: String(raw.frame || 'map'),
    sourceFrame: String(raw.source_frame ?? raw.sourceFrame ?? 'map'),
    filtered: Boolean(raw.filtered),
    sampleCount: Math.max(0, Number(raw.sample_count ?? raw.sampleCount) || 0),
    needFrames: Math.max(1, Number(raw.need_frames ?? raw.needFrames) || 10),
    palletWidth: Number.isFinite(w) && w > 0 ? w : DEFAULT_PALLET_WIDTH_MM,
    palletLength: Number.isFinite(l) && l > 0 ? l : 0,
    pose,
    rawPose,
    rawLocal,
    rawSamples,
    refLine,
    timeSync
  }
}

function poseEqual(a: PalletPose | null, b: PalletPose | null): boolean {
  if (a === b) return true
  if (!a || !b) return false
  return (
    Math.abs(a.x - b.x) < 0.2 &&
    Math.abs(a.y - b.y) < 0.2 &&
    Math.abs(a.th - b.th) < 0.05
  )
}

export function palletDetectEqual(a: PalletDetectSnapshot | null, b: PalletDetectSnapshot | null): boolean {
  if (a === b) return true
  if (!a || !b) return false
  if (
    a.version !== b.version ||
    a.active !== b.active ||
    a.stage !== b.stage ||
    a.filtered !== b.filtered ||
    a.sampleCount !== b.sampleCount ||
    a.rawSamples.length !== b.rawSamples.length ||
    a.palletWidth !== b.palletWidth ||
    a.palletLength !== b.palletLength
  ) {
    return false
  }
  if (!poseEqual(a.pose, b.pose) || !poseEqual(a.rawPose, b.rawPose) || !poseEqual(a.rawLocal, b.rawLocal)) {
    return false
  }
  if (Boolean(a.refLine) !== Boolean(b.refLine)) return false
  if (a.refLine && b.refLine) {
    if (
      Math.abs(a.refLine[0].x - b.refLine[0].x) >= 0.5 ||
      Math.abs(a.refLine[0].y - b.refLine[0].y) >= 0.5 ||
      Math.abs(a.refLine[1].x - b.refLine[1].x) >= 0.5 ||
      Math.abs(a.refLine[1].y - b.refLine[1].y) >= 0.5
    ) {
      return false
    }
  }
  if (Boolean(a.timeSync) !== Boolean(b.timeSync)) return false
  if (a.timeSync && b.timeSync) {
    if (
      a.timeSync.poseDiffMs !== b.timeSync.poseDiffMs ||
      a.timeSync.maxAbsPoseDiffMs !== b.timeSync.maxAbsPoseDiffMs ||
      a.timeSync.camAgeMs !== b.timeSync.camAgeMs ||
      a.timeSync.syncRejectCount !== b.timeSync.syncRejectCount ||
      a.timeSync.syncOk !== b.timeSync.syncOk ||
      a.timeSync.thresholdMs !== b.timeSync.thresholdMs
    ) {
      return false
    }
  }
  return true
}

export function fixAngleDeg(deg: number): number {
  let a = deg
  while (a > 180) a -= 360
  while (a < -180) a += 360
  return a
}

export interface PalletGeometry {
  frontCenter: PalletPoint2D
  corners: [PalletPoint2D, PalletPoint2D, PalletPoint2D, PalletPoint2D] // [frontLeft, frontRight, backRight, backLeft]
  frontEdge: [PalletPoint2D, PalletPoint2D]
  pockets: [PalletPoint2D[], PalletPoint2D[]]
  normalTip: PalletPoint2D
  axisEnd: PalletPoint2D
  widthMm: number
  depthMm: number
  isDefaultDepth: boolean
}

/**
 * 依据「栈板前沿面中心位姿 (x, y, th)」生成地图世界坐标几何：
 * - th（度）为前沿面外法线方向（指向来车 +x）
 * - 栈板主体沿 th + 180°（即 -u）方向向后延伸 depthMm
 * - 前沿面沿 th ± 90°（即 ±v）方向展开 ±widthMm/2
 */
export function buildPalletGeometry(
  pose: PalletPose,
  widthMm: number,
  lengthMm: number,
  axisExtendMm = 2600
): PalletGeometry {
  const w = Number.isFinite(widthMm) && widthMm > 0 ? widthMm : DEFAULT_PALLET_WIDTH_MM
  const isDefaultDepth = !(Number.isFinite(lengthMm) && lengthMm > 0)
  const d = isDefaultDepth ? DEFAULT_PALLET_DEPTH_MM : lengthMm

  const rad = (pose.th * Math.PI) / 180
  const ux = Math.cos(rad)
  const uy = Math.sin(rad)
  const vx = -uy
  const vy = ux

  const pt = (alongU: number, alongV: number): PalletPoint2D => ({
    x: pose.x + alongU * ux + alongV * vx,
    y: pose.y + alongU * uy + alongV * vy
  })

  const hw = w / 2
  const fl = pt(0, hw)
  const fr = pt(0, -hw)
  const br = pt(-d, -hw)
  const bl = pt(-d, hw)

  const pocketDepth = Math.min(d * 0.72, 850)
  const pOuter = hw * 0.82
  const pInner = hw * 0.22
  const leftPocket: PalletPoint2D[] = [pt(0, pOuter), pt(0, pInner), pt(-pocketDepth, pInner), pt(-pocketDepth, pOuter)]
  const rightPocket: PalletPoint2D[] = [
    pt(0, -pInner),
    pt(0, -pOuter),
    pt(-pocketDepth, -pOuter),
    pt(-pocketDepth, -pInner)
  ]

  return {
    frontCenter: { x: pose.x, y: pose.y },
    corners: [fl, fr, br, bl],
    frontEdge: [fl, fr],
    pockets: [leftPocket, rightPocket],
    normalTip: pt(Math.min(480, Math.max(260, w * 0.35)), 0),
    axisEnd: pt(axisExtendMm, 0),
    widthMm: w,
    depthMm: d,
    isDefaultDepth
  }
}

export interface PalletAlignmentMetrics {
  /** 车体中心沿栈板外法线方向的纵向距离（mm，正值表示车在栈板进叉面前方） */
  longitudinalMm: number
  /** 车体中心相对栈板中轴线的横向偏差（mm，左正右负） */
  lateralMm: number
  /** 车体航向相对栈板法线航向的角度偏差（度，归一化到 [-180, 180]） */
  headingDeg: number
}

export function computePalletAlignment(
  robotPose: readonly [number, number, number],
  palletPose: PalletPose
): PalletAlignmentMetrics {
  const rad = (palletPose.th * Math.PI) / 180
  const ux = Math.cos(rad)
  const uy = Math.sin(rad)
  const vx = -uy
  const vy = ux
  const dx = robotPose[0] - palletPose.x
  const dy = robotPose[1] - palletPose.y
  return {
    longitudinalMm: dx * ux + dy * uy,
    lateralMm: dx * vx + dy * vy,
    headingDeg: fixAngleDeg(robotPose[2] - palletPose.th)
  }
}

export interface FpvCalibration {
  source?: string
  fx: number
  fy: number
  cx: number
  cy: number
  posX: number
  posY: number
  posZ: number
  rotX: number
  rotY: number
  rotZ: number
  calibWidth: number
  calibHeight: number
  forkSpacingMm?: number
  forkYmm?: number
}

export interface FpvPixelPoint {
  x: number
  y: number
}

export interface FpvLineSegment {
  p1: FpvPixelPoint
  p2: FpvPixelPoint
}

export interface FpvDistanceTick {
  distMm: number
  label: string
  p1: FpvPixelPoint
  p2: FpvPixelPoint
}

export interface FpvForkGuides {
  width: number
  height: number
  centerLine: FpvLineSegment
  leftForkLine: FpvLineSegment
  rightForkLine: FpvLineSegment
  vanishingPoint: FpvPixelPoint | null
  distanceTicks: FpvDistanceTick[]
}

/**
 * 依据栈板相机标定内外参（camera-pallet.json / ROS /pallet_process_node）
 * 将叉车货叉平面上的中轴线、左右插齿中心线与距离标尺反投影到相机图像像素坐标。
 * 约定：R = Rz(rotZ) * Ry(rotY) * Rx(rotX)，p_cam = R * (p_fork - t)。
 */
export function buildFpvForkGuides(calib: FpvCalibration | null | undefined): FpvForkGuides | null {
  if (!calib) return null
  const { fx, fy, cx, cy, posX, posY, posZ, rotX, rotY, rotZ } = calib
  const width = Number(calib.calibWidth)
  const height = Number(calib.calibHeight)
  const nums = [fx, fy, cx, cy, posX, posY, posZ, rotX, rotY, rotZ, width, height]
  if (!nums.every((v) => Number.isFinite(v)) || fx <= 0 || fy <= 0 || width <= 0 || height <= 0) {
    return null
  }

  const ax = (rotX * Math.PI) / 180
  const ay = (rotY * Math.PI) / 180
  const az = (rotZ * Math.PI) / 180
  const cxR = Math.cos(ax)
  const sxR = Math.sin(ax)
  const cyR = Math.cos(ay)
  const syR = Math.sin(ay)
  const czR = Math.cos(az)
  const szR = Math.sin(az)

  // R = Rz * Ry * Rx
  const r00 = czR * cyR
  const r01 = czR * syR * sxR - szR * cxR
  const r02 = czR * syR * cxR + szR * sxR
  const r10 = szR * cyR
  const r11 = szR * syR * sxR + czR * cxR
  const r12 = szR * syR * cxR - czR * sxR
  const r20 = -syR
  const r21 = cyR * sxR
  const r22 = cyR * cxR

  const projectPoint = (xf: number, yf: number, zf: number): FpvPixelPoint | null => {
    const dx = xf - posX
    const dy = yf - posY
    const dz = zf - posZ
    const xCam = r00 * dx + r01 * dy + r02 * dz
    const yCam = r10 * dx + r11 * dy + r12 * dz
    const zCam = r20 * dx + r21 * dy + r22 * dz
    if (zCam <= 50) return null
    return {
      x: (fx * xCam) / zCam + cx,
      y: (fy * yCam) / zCam + cy
    }
  }

  const spacing = Number.isFinite(calib.forkSpacingMm) && (calib.forkSpacingMm as number) > 50
    ? (calib.forkSpacingMm as number)
    : 560
  const halfFork = spacing / 2
  const forkY = Number.isFinite(calib.forkYmm) ? (calib.forkYmm as number) : 0
  const zNear = Math.max(120, posZ + 200)

  const c1 = projectPoint(0, forkY, zNear)
  const c2 = projectPoint(0, forkY, 4000)
  const l1 = projectPoint(-halfFork, forkY, zNear)
  const l2 = projectPoint(-halfFork, forkY, 3500)
  const r1 = projectPoint(halfFork, forkY, zNear)
  const r2 = projectPoint(halfFork, forkY, 3500)
  if (!c1 || !c2 || !l1 || !l2 || !r1 || !r2) return null

  const vanishingPoint = r22 > 0.01 ? { x: (fx * r02) / r22 + cx, y: (fy * r12) / r22 + cy } : null

  const distanceTicks: FpvDistanceTick[] = []
  for (const distMm of [1000, 1500, 2000, 3000]) {
    const p1 = projectPoint(-halfFork, forkY, distMm)
    const p2 = projectPoint(halfFork, forkY, distMm)
    if (p1 && p2) {
      distanceTicks.push({
        distMm,
        label: `${(distMm / 1000).toFixed(1)}m`,
        p1,
        p2
      })
    }
  }

  return {
    width,
    height,
    centerLine: { p1: c1, p2: c2 },
    leftForkLine: { p1: l1, p2: l2 },
    rightForkLine: { p1: r1, p2: r2 },
    vanishingPoint,
    distanceTicks
  }
}
