<template>
  <div ref="hostEl" class="cal-3d-stage" :class="`theme-${theme}`" data-testid="calibration-3d-stage">
    <!-- 左上角步骤与固定参数 HUD（不随车体运动抖动，保证数值清晰可读） -->
    <div class="stage-top-left">
      <div class="stage-card">
        <div class="stage-card-head">
          <span class="stage-pill" :class="{ running: running }">
            {{ running ? `实时同步 ${runIndexText}` : '3D 动作预览' }}
          </span>
          <strong class="stage-step-name">{{ stepTitle }}</strong>
        </div>
        <p v-if="stepSummary" class="stage-step-desc">{{ stepSummary }}</p>
      </div>

      <div
        v-if="calloutLines.length"
        class="callout-badge"
        :class="{ warn: isWait60 }"
        data-testid="calibration-3d-callout"
      >
        <span class="callout-dot" />
        <div class="callout-lines">
          <div v-for="(line, i) in calloutLines" :key="i" class="callout-line">{{ line }}</div>
        </div>
      </div>
    </div>

    <!-- 右上角视角切换 -->
    <div class="stage-top-right">
      <button type="button" class="cam-btn" :class="{ on: camMode === 'auto' }" @click="setCameraPreset('auto')">
        自动机位
      </button>
      <button type="button" class="cam-btn" :class="{ on: camMode === 'top' }" @click="setCameraPreset('top')">
        俯视
      </button>
      <button type="button" class="cam-btn" :class="{ on: camMode === 'side' }" @click="setCameraPreset('side')">
        侧视
      </button>
    </div>

    <!-- 语音播报胶囊（动作前安全提醒） -->
    <div v-if="voiceText" class="voice-pill" data-testid="calibration-voice-pill">
      <span class="voice-bars" aria-hidden="true">
        <i class="b1" />
        <i class="b2" />
        <i class="b3" />
      </span>
      <span class="voice-text">车载播报：「{{ voiceText }}」</span>
    </div>

    <!-- 底部遥测/净空说明条 -->
    <div class="stage-bottom">
      <span class="bottom-chip">{{ bottomLeftText }}</span>
      <span v-if="bottomRightText" class="bottom-chip mono">{{ bottomRightText }}</span>
    </div>

    <!-- WebGL 不可用或模型加载中提示 -->
    <div v-if="note" class="stage-note">{{ note }}</div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { disposeVehicle, loadVehicleModel, type VehicleModel } from '@/vehicle/model'

export type CalibrationStageTheme = 'web' | 'hmi-light' | 'hmi-dark'

const props = withDefaults(
  defineProps<{
    stepId: string
    stepTitle: string
    stepSummary?: string
    running?: boolean
    runIndexText?: string
    subPhase?: string
    progressPct?: number
    countdownSec?: number
    forkCycle?: number
    theme?: CalibrationStageTheme
    calloutLines?: string[]
    voiceText?: string
    bottomLeftText?: string
    bottomRightText?: string
    /** 真车实时遥测（运行态完全由真车状态驱动，不再播放固定演示动画） */
    pose?: [number, number, number]
    steerAngleDeg?: number | null
    velMmps?: number
    forkHeightMm?: number | null
    forkCurDisMm?: number | null
  }>(),
  {
    stepSummary: '',
    running: false,
    runIndexText: '',
    subPhase: '',
    progressPct: 0,
    countdownSec: 0,
    forkCycle: 0,
    theme: 'web',
    calloutLines: () => [],
    voiceText: '',
    bottomLeftText: '',
    bottomRightText: '',
    pose: () => [0, 0, 0],
    steerAngleDeg: null,
    velMmps: 0,
    forkHeightMm: null,
    forkCurDisMm: null
  }
)

const hostEl = ref<HTMLElement | null>(null)
const note = ref('正在加载 r15-forklift.glb 真车 3D 模型…')
const camMode = ref<'auto' | 'top' | 'side'>('auto')
const isWait60 = computed(() => props.stepId === 'CalWheelLimit' && (props.subPhase === 'wait_60s' || props.countdownSec > 0))

// 主题配色表
const THEME_COLORS: Record<
  CalibrationStageTheme,
  { bg: number; grid1: number; grid2: number; accent: number; warn: number; info: number; wall: number }
> = {
  web: { bg: 0x080e0a, grid1: 0x2a4528, grid2: 0x142117, accent: 0xb6ff3b, warn: 0xf5b942, info: 0x38bdf8, wall: 0xf5b942 },
  'hmi-light': { bg: 0xe6edf6, grid1: 0x94a8c4, grid2: 0xcbd7e8, accent: 0x1d4ed8, warn: 0xd97706, info: 0x0284c7, wall: 0xd97706 },
  'hmi-dark': { bg: 0x0b1220, grid1: 0x253856, grid2: 0x162238, accent: 0x38bdf8, warn: 0xfbbf24, info: 0x38bdf8, wall: 0xfbbf24 }
}

// 每个标定步骤的 3D 机位配置（相对车体中心；r15-forklift.glb 中车尾舵轮在 +Z，前货叉在 -Z）
interface CamPose {
  pos: [number, number, number]
  target: [number, number, number]
}

const STEP_CAMERAS: Record<string, CamPose> = {
  CalWheelZero: { pos: [2.4, 1.85, 3.3], target: [0, 0.45, 0.4] },
  CalWheelRadius: { pos: [3.2, 1.1, 1.2], target: [0, 0.35, 0.5] },
  CalWheelBase: { pos: [3.2, 2.9, 2.3], target: [0, 0.35, 0] },
  CalWheelBaseHigh: { pos: [3.4, 2.3, 1.6], target: [0, 0.8, -0.2] },
  CalWheelLimit: { pos: [2.7, 3.2, 2.8], target: [0, 0.35, 0.3] },
  CalResetLocation: { pos: [3.8, 3.2, 3.4], target: [0, 0.7, -0.6] },
  CalLaserYaw: { pos: [3.8, 3.2, 3.0], target: [0, 0.7, -0.7] },
  CalLaserX: { pos: [3.5, 2.7, 2.8], target: [0, 0.7, -0.3] },
  CalLidar3dYaw: { pos: [3.6, 2.8, 2.4], target: [0, 1.2, -0.2] },
  CalLidar3dSe2: { pos: [3.8, 3.1, 2.8], target: [0, 1.1, -0.1] },
  CalFork: { pos: [2.8, 1.55, -2.9], target: [0, 0.45, -0.9] }
}

let renderer: THREE.WebGLRenderer | null = null
let scene: THREE.Scene | null = null
let camera: THREE.PerspectiveCamera | null = null
let controls: OrbitControls | null = null
let observer: ResizeObserver | null = null
let vehicle: VehicleModel | null = null
let rigGroup: THREE.Group | null = null
/** 绑定在车体上的辅助线组（轴距标尺、货叉标尺、激光扇面等），随车体同步平移与旋转 */
let rigOverlayGroup: THREE.Group | null = null
let floorGrid: THREE.GridHelper | null = null
/** 固定在世界场地坐标系的参考层（地面轨道、旋转圈、60s回稳环、三面墙） */
let overlayGroup: THREE.Group | null = null
let countdownRing: THREE.Mesh | null = null

let rafId = 0
let stopped = false
let clockSec = 0
let lastTs = 0
let lastRenderMs = 0
let userDragged = false
let reducedMotion = false
let needsStaticRender = false

// 运行态真车位姿参考原点与平滑插值状态
let originPose: [number, number, number] | null = null
let lastPoseThDeg: number | null = null
let unwrappedYawRad = 0
let livePosX = 0
let livePosZ = 0
let liveRotY = 0
let liveSteerRad = 0
let liveForkExtendM = 0
let liveForkLiftM = 0

// 相机平滑目标
const camGoalPos = new THREE.Vector3(2.4, 1.85, 3.3)
const camGoalTarget = new THREE.Vector3(0, 0.45, 0.4)

// 保存原始材质与节点初始位姿，便于切换步骤时无损还原
interface SavedMatEntry {
  mesh: THREE.Mesh
  origMaterial: THREE.Material | THREE.Material[]
  cloned: THREE.Material[]
}
let activeHighlights: SavedMatEntry[] = []
const forkOrigPos = new Map<THREE.Object3D, THREE.Vector3>()
let mastOrigY = 0
let driveWheelOrigRotY = 0

function themeColors() {
  return THEME_COLORS[props.theme] || THEME_COLORS.web
}

function disposeObj(obj: THREE.Object3D) {
  obj.traverse((child) => {
    const m = child as THREE.Mesh
    if (m.geometry) m.geometry.dispose()
    const mat = (m as THREE.Mesh | THREE.Line).material
    if (Array.isArray(mat)) mat.forEach((x) => x.dispose())
    else if (mat) mat.dispose()
  })
}

function clearHighlights() {
  for (const entry of activeHighlights) {
    entry.mesh.material = entry.origMaterial
    entry.cloned.forEach((m) => m.dispose())
  }
  activeHighlights = []
}

function highlightObjects(objects: Array<THREE.Object3D | null | undefined>, hexColor: number) {
  clearHighlights()
  const seen = new Set<THREE.Mesh>()
  for (const root of objects) {
    if (!root) continue
    root.traverse((child) => {
      const mesh = child as THREE.Mesh
      if (!mesh.isMesh || !mesh.visible || seen.has(mesh)) return
      seen.add(mesh)
      const orig = mesh.material
      const list = Array.isArray(orig) ? orig : [orig]
      const cloned: THREE.Material[] = list.map((mat) => {
        const c = mat.clone() as THREE.MeshStandardMaterial
        if ('emissive' in c && c.emissive) {
          c.emissive.setHex(hexColor)
          c.emissiveIntensity = 0.72
        } else if ('color' in c && c.color) {
          c.color.lerp(new THREE.Color(hexColor), 0.55)
        }
        return c
      })
      mesh.material = Array.isArray(orig) ? cloned : cloned[0]
      activeHighlights.push({ mesh, origMaterial: orig, cloned })
    })
  }
}

function clearGroup(grp: THREE.Group | null) {
  if (!grp) return
  while (grp.children.length) {
    const ch = grp.children[0]
    grp.remove(ch)
    disposeObj(ch)
  }
}

function applyStepVisuals() {
  if (!scene || !overlayGroup || !rigOverlayGroup) return
  clearGroup(overlayGroup)
  clearGroup(rigOverlayGroup)
  countdownRing = null

  const tc = themeColors()
  const step = props.stepId

  // 1. 高亮真车 GLB 对应机械部件
  if (vehicle) {
    const p = vehicle.parts
    if (step === 'CalWheelZero' || step === 'CalWheelRadius' || step === 'CalWheelLimit') {
      highlightObjects([p.driveWheel], tc.accent)
    } else if (step === 'CalWheelBase') {
      highlightObjects([p.driveWheel, ...p.loadWheels], tc.accent)
    } else if (step === 'CalWheelBaseHigh') {
      highlightObjects([p.driveWheel, ...p.loadWheels, ...p.forks, p.mastInner], tc.accent)
    } else if (step === 'CalResetLocation' || step === 'CalLaserYaw' || step === 'CalLaserX') {
      highlightObjects([p.laser2d], tc.info)
    } else if (step === 'CalLidar3dYaw' || step === 'CalLidar3dSe2') {
      highlightObjects([p.lidar3d], tc.info)
    } else if (step === 'CalFork') {
      highlightObjects([...p.forks], tc.warn)
    } else {
      clearHighlights()
    }
  }

  // 2. 构建步骤专属 3D 场地/标尺叠加层
  const makeLine = (pts: [number, number, number][], color: number, dashed = false) => {
    const geom = new THREE.BufferGeometry().setFromPoints(pts.map((v) => new THREE.Vector3(v[0], v[1], v[2])))
    const mat = dashed
      ? new THREE.LineDashedMaterial({ color, dashSize: 0.16, gapSize: 0.1 })
      : new THREE.LineBasicMaterial({ color })
    const line = new THREE.Line(geom, mat)
    if (dashed) line.computeLineDistances()
    return line
  }

  // 世界坐标系：直线往返轨道（零位 / 轮径 / 3D 激光直线）
  if (step === 'CalWheelZero' || step === 'CalWheelRadius' || step === 'CalLidar3dYaw' || step === 'CalLidar3dSe2') {
    const len = step === 'CalWheelRadius' ? 1.8 : 3.2
    overlayGroup.add(makeLine([[0, 0.02, -len], [0, 0.02, len]], tc.accent, true))
    if (step === 'CalWheelRadius') {
      // 定位位移 vs 里程计位移双标尺
      overlayGroup.add(makeLine([[0.85, 0.03, -1.0], [0.85, 0.03, 1.0]], tc.info, false))
      overlayGroup.add(makeLine([[1.02, 0.03, -1.0], [1.02, 0.03, 0.94]], tc.warn, false))
    }
  }

  // 原地旋转地面圆环（世界坐标系） + 轴距 3D 标尺线（绑定车体 rigOverlayGroup，随车同步旋转）
  if (step === 'CalWheelBase' || step === 'CalWheelBaseHigh' || step === 'CalWheelLimit' || step === 'CalLidar3dSe2' || step === 'CalLaserX') {
    const ringGeom = new THREE.RingGeometry(1.75, 1.82, 64)
    const ringMat = new THREE.MeshBasicMaterial({ color: tc.accent, side: THREE.DoubleSide, transparent: true, opacity: 0.38 })
    const ring = new THREE.Mesh(ringGeom, ringMat)
    ring.rotation.x = -Math.PI / 2
    ring.position.y = 0.015
    overlayGroup.add(ring)

    if (step === 'CalWheelLimit') {
      // 60 秒回稳琥珀光环
      const wGeom = new THREE.RingGeometry(1.9, 2.02, 64)
      const wMat = new THREE.MeshBasicMaterial({ color: tc.warn, side: THREE.DoubleSide, transparent: true, opacity: 0.0 })
      countdownRing = new THREE.Mesh(wGeom, wMat)
      countdownRing.rotation.x = -Math.PI / 2
      countdownRing.position.y = 0.02
      overlayGroup.add(countdownRing)
    }

    if ((step === 'CalWheelBase' || step === 'CalWheelBaseHigh') && vehicle) {
      const zCenter = (vehicle.loadWheelZ + vehicle.driveWheelZ) / 2
      const z1 = vehicle.loadWheelZ - zCenter
      const z2 = vehicle.driveWheelZ - zCenter
      // 挂在 rigOverlayGroup 下，车体转多少度，轴距测量线就同步转多少度
      rigOverlayGroup.add(makeLine([[0.72, 0.14, z1], [0.72, 0.14, z2]], tc.accent, false))
      rigOverlayGroup.add(makeLine([[0.6, 0.14, z1], [0.84, 0.14, z1]], tc.accent, false))
      rigOverlayGroup.add(makeLine([[0.6, 0.14, z2], [0.84, 0.14, z2]], tc.accent, false))
      // 两条垂直引线连向车轮轴线，视觉对应关系更清晰
      rigOverlayGroup.add(makeLine([[0.28, 0.14, z1], [0.6, 0.14, z1]], tc.accent, true))
      rigOverlayGroup.add(makeLine([[0.18, 0.14, z2], [0.6, 0.14, z2]], tc.accent, true))
    }
  }

  // 2D 激光三面墙标定区（世界坐标系） + 2D 激光扇面（绑定车体 rigOverlayGroup）
  if (step === 'CalResetLocation' || step === 'CalLaserYaw' || step === 'CalLaserX') {
    const wallMat = new THREE.MeshBasicMaterial({
      color: tc.wall,
      transparent: true,
      opacity: 0.14,
      side: THREE.DoubleSide
    })
    const makeWall = (w: number, h: number, x: number, z: number, ry: number) => {
      const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w, h), wallMat)
      mesh.position.set(x, h / 2, z)
      mesh.rotation.y = ry
      const edges = new THREE.LineSegments(
        new THREE.EdgesGeometry(mesh.geometry),
        new THREE.LineBasicMaterial({ color: tc.wall, transparent: true, opacity: 0.72 })
      )
      mesh.add(edges)
      return mesh
    }
    overlayGroup.add(makeWall(4.2, 1.8, 0, -3.4, 0))
    overlayGroup.add(makeWall(4.6, 1.8, -2.1, -1.1, Math.PI / 2))
    overlayGroup.add(makeWall(4.6, 1.8, 2.1, -1.1, -Math.PI / 2))

    const fanMat = new THREE.MeshBasicMaterial({ color: tc.info, transparent: true, opacity: 0.22, side: THREE.DoubleSide })
    const fan = new THREE.Mesh(new THREE.CircleGeometry(2.6, 36, -Math.PI * 0.85, Math.PI * 0.7), fanMat)
    fan.rotation.x = -Math.PI / 2
    fan.position.y = 0.35
    rigOverlayGroup.add(fan)
  }

  // 3D 主激光 Mid-360 半球扫描射线（绑定车体 rigOverlayGroup）
  if (step === 'CalLidar3dYaw' || step === 'CalLidar3dSe2') {
    const rayColor = tc.info
    for (let i = 0; i < 16; i++) {
      const ang = (i / 16) * Math.PI * 2
      const r = 2.4
      rigOverlayGroup.add(makeLine([[0, 2.05, 0.05], [Math.cos(ang) * r, 0.65, Math.sin(ang) * r]], rayColor, false))
    }
  }

  // 货叉伸缩行程标尺（绑定车体 rigOverlayGroup）
  if (step === 'CalFork') {
    rigOverlayGroup.add(makeLine([[0.58, 0.16, -0.55], [0.58, 0.16, -1.85]], tc.warn, false))
    rigOverlayGroup.add(makeLine([[0.48, 0.16, -0.55], [0.68, 0.16, -0.55]], tc.warn, false))
    rigOverlayGroup.add(makeLine([[0.48, 0.16, -1.85], [0.68, 0.16, -1.85]], tc.warn, false))
  }
}

function setCameraPreset(mode: 'auto' | 'top' | 'side') {
  camMode.value = mode
  userDragged = false
  if (mode === 'top') {
    camGoalPos.set(0.01, 6.2, 0.01)
    camGoalTarget.set(0, 0.2, 0)
  } else if (mode === 'side') {
    camGoalPos.set(4.8, 1.35, 0.1)
    camGoalTarget.set(0, 0.75, 0)
  } else {
    const preset = STEP_CAMERAS[props.stepId] || STEP_CAMERAS.CalWheelZero
    camGoalPos.set(preset.pos[0], preset.pos[1], preset.pos[2])
    camGoalTarget.set(preset.target[0], preset.target[1], preset.target[2])
  }
  if (reducedMotion && camera && controls) {
    camera.position.copy(camGoalPos)
    controls.target.copy(camGoalTarget)
    controls.update()
  }
  scheduleStaticRender()
}

function updateThemeScene() {
  if (!scene) return
  const tc = themeColors()
  scene.background = new THREE.Color(tc.bg)
  if (floorGrid) {
    scene.remove(floorGrid)
    disposeObj(floorGrid)
  }
  floorGrid = new THREE.GridHelper(12, 24, tc.grid1, tc.grid2)
  floorGrid.position.y = 0.002
  scene.add(floorGrid)
  applyStepVisuals()
  scheduleStaticRender()
}

function normDeg(deg: number): number {
  let d = deg
  while (d > 180) d -= 360
  while (d < -180) d += 360
  return d
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, v))
}

function smoothStep(t: number): number {
  const c = clamp(t, 0, 1)
  return c * c * (3 - 2 * c)
}

function resetOriginPose() {
  const p = props.pose || [0, 0, 0]
  originPose = [Number(p[0]) || 0, Number(p[1]) || 0, Number(p[2]) || 0]
  lastPoseThDeg = originPose[2]
  unwrappedYawRad = 0
  livePosX = 0
  livePosZ = 0
  liveRotY = 0
}

function updateAnimation(dt: number) {
  clockSec += dt
  if (!rigGroup || !vehicle) return

  const step = props.stepId
  const running = props.running
  let moveX = 0
  let moveZ = 0
  let rotY = 0
  let steerRad = 0
  let forkExtendM = 0
  let forkLiftM = 0
  let waitOpacity = 0

  if (running) {
    // 运行态：严格由真车实时位姿、舵角、叉高与货叉伸缩驱动（真车静止则 3D 车体静止，绝不播假动画）
    if (!originPose) resetOriginPose()
    const [ox, oy, oth] = originPose!
    const p = props.pose || [0, 0, 0]
    const cx = Number(p[0]) || 0
    const cy = Number(p[1]) || 0
    const cth = Number(p[2]) || 0

    if (lastPoseThDeg !== null) {
      unwrappedYawRad += (normDeg(cth - lastPoseThDeg) * Math.PI) / 180
    }
    lastPoseThDeg = cth

    // 将世界位移投影到标定起点车体坐标系：robot +X -> scene +Z，robot +Y -> scene +X
    const rad = (oth * Math.PI) / 180
    const dxMm = cx - ox
    const dyMm = cy - oy
    const localFwdM = (Math.cos(rad) * dxMm + Math.sin(rad) * dyMm) / 1000
    const localLatM = (-Math.sin(rad) * dxMm + Math.cos(rad) * dyMm) / 1000

    // 长直行（4m）适当缩放映射到舞台 2.4m 范围，避免车体跑出画面；旋转/短程接近 1:1
    const dispScale =
      step === 'CalWheelZero' || step === 'CalLidar3dYaw' || step === 'CalLidar3dSe2' || step === 'CalLaserYaw' ? 0.55 : 0.9
    const targetZ = clamp(localFwdM * dispScale, -2.5, 2.5)
    const targetX = clamp(localLatM * dispScale, -1.6, 1.6)
    const targetRotY = unwrappedYawRad
    const targetSteer =
      props.steerAngleDeg != null && Number.isFinite(props.steerAngleDeg) ? (props.steerAngleDeg * Math.PI) / 180 : 0
    const targetForkExtend =
      props.forkCurDisMm != null && Number.isFinite(props.forkCurDisMm) ? clamp(props.forkCurDisMm / 1000, 0, 0.7) : 0
    const targetForkLift =
      props.forkHeightMm != null && Number.isFinite(props.forkHeightMm)
        ? clamp(((props.forkHeightMm - 75) / 1000) * 1.4, 0, 0.45)
        : 0

    const alpha = Math.min(1, dt * 10)
    livePosX += (targetX - livePosX) * alpha
    livePosZ += (targetZ - livePosZ) * alpha
    liveRotY += (targetRotY - liveRotY) * alpha
    liveSteerRad += (targetSteer - liveSteerRad) * alpha
    liveForkExtendM += (targetForkExtend - liveForkExtendM) * alpha
    liveForkLiftM += (targetForkLift - liveForkLiftM) * alpha

    moveX = livePosX
    moveZ = livePosZ
    rotY = liveRotY
    steerRad = liveSteerRad
    forkExtendM = liveForkExtendM
    forkLiftM = liveForkLiftM
    if (isWait60.value) {
      waitOpacity = 0.48 + 0.32 * Math.sin(clockSec * 2.4)
    }
  } else {
    // 待机 3D 动作预览：舒缓节奏 + 端点短暂停顿，方便看清动作轨迹与对应部位
    if (step === 'CalWheelZero') {
      const u = (clockSec % 11.0) / 11.0
      if (u < 0.38) moveZ = -1.2 + smoothStep(u / 0.38) * 2.4
      else if (u < 0.5) moveZ = 1.2
      else if (u < 0.88) moveZ = 1.2 - smoothStep((u - 0.5) / 0.38) * 2.4
      else moveZ = -1.2
      steerRad = Math.sin(u * Math.PI * 2) * 0.06
    } else if (step === 'CalWheelRadius') {
      const u = (clockSec % 10.0) / 10.0
      if (u < 0.38) moveZ = -0.7 + smoothStep(u / 0.38) * 1.4
      else if (u < 0.5) moveZ = 0.7
      else if (u < 0.88) moveZ = 0.7 - smoothStep((u - 0.5) / 0.38) * 1.4
      else moveZ = -0.7
    } else if (step === 'CalWheelBase') {
      const u = (clockSec % 13.0) / 13.0
      steerRad = Math.PI / 2
      rotY = u * Math.PI * 2
    } else if (step === 'CalWheelBaseHigh') {
      const u = (clockSec % 15.0) / 15.0
      if (u < 0.2) forkLiftM = smoothStep(u / 0.2) * 0.28
      else if (u < 0.8) {
        forkLiftM = 0.28
        steerRad = Math.PI / 2
        rotY = ((u - 0.2) / 0.6) * Math.PI * 2
      } else {
        forkLiftM = (1 - smoothStep((u - 0.8) / 0.2)) * 0.28
      }
    } else if (step === 'CalWheelLimit') {
      const u = (clockSec % 14.0) / 14.0
      if (u < 0.3) {
        steerRad = Math.PI / 2
        rotY = smoothStep(u / 0.3) * Math.PI
      } else if (u < 0.68) {
        rotY = Math.PI
        waitOpacity = 0.45 + 0.32 * Math.sin(clockSec * 2.5)
      } else {
        steerRad = -Math.PI / 2
        rotY = Math.PI * (1 - smoothStep((u - 0.68) / 0.32))
      }
    } else if (step === 'CalResetLocation') {
      const u = (clockSec % 11.0) / 11.0
      steerRad = Math.PI / 2
      rotY = u < 0.72 ? (0.25 + smoothStep(u / 0.72) * 0.75) * Math.PI : Math.PI
    } else if (step === 'CalLaserYaw') {
      const u = (clockSec % 10.0) / 10.0
      moveZ = u < 0.75 ? 0.5 - smoothStep(u / 0.75) * 1.5 : -1.0
    } else if (step === 'CalLaserX') {
      const u = (clockSec % 11.0) / 11.0
      steerRad = Math.PI / 2
      rotY = u < 0.75 ? smoothStep(u / 0.75) * Math.PI : Math.PI
    } else if (step === 'CalLidar3dYaw') {
      const u = (clockSec % 11.0) / 11.0
      if (u < 0.38) moveZ = -1.1 + smoothStep(u / 0.38) * 2.2
      else if (u < 0.5) moveZ = 1.1
      else if (u < 0.88) moveZ = 1.1 - smoothStep((u - 0.5) / 0.38) * 2.2
      else moveZ = -1.1
    } else if (step === 'CalLidar3dSe2') {
      const u = (clockSec % 16.0) / 16.0
      if (u < 0.5) {
        const s = u / 0.5
        moveZ = Math.sin(s * Math.PI * 2) * 1.05
      } else {
        steerRad = Math.PI / 2
        rotY = ((u - 0.5) / 0.5) * Math.PI * 2
      }
    } else if (step === 'CalFork') {
      const u = (clockSec % 9.0) / 9.0
      if (u < 0.4) forkExtendM = smoothStep(u / 0.4) * 0.58
      else if (u < 0.55) forkExtendM = 0.58
      else if (u < 0.9) forkExtendM = (1 - smoothStep((u - 0.55) / 0.35)) * 0.58
      else forkExtendM = 0
    }
  }

  rigGroup.position.set(moveX, 0, moveZ)
  rigGroup.rotation.set(0, rotY, 0)

  if (countdownRing) {
    const mat = countdownRing.material as THREE.MeshBasicMaterial
    mat.opacity = waitOpacity
  }

  // 驱动真车 GLB 内部部件动画（舵轮转向 / 货叉前伸与升降）
  if (vehicle.parts.driveWheel) {
    vehicle.parts.driveWheel.rotation.y = driveWheelOrigRotY + steerRad
  }
  for (const fk of vehicle.parts.forks) {
    const base = forkOrigPos.get(fk)
    if (base) {
      fk.position.set(base.x, base.y + forkLiftM, base.z - forkExtendM)
    }
  }
  if (vehicle.parts.mastInner) {
    vehicle.parts.mastInner.position.y = mastOrigY + forkLiftM * 0.65
  }

  // 相机平滑跟随预设机位
  if (camera && controls && !userDragged) {
    camera.position.lerp(camGoalPos, 0.08)
    controls.target.lerp(camGoalTarget, 0.08)
    controls.update()
  }
}

function renderOnce(dt = 0) {
  updateAnimation(dt)
  if (renderer && scene && camera) {
    renderer.render(scene, camera)
  }
}

function scheduleStaticRender() {
  if (!reducedMotion || stopped || needsStaticRender) return
  needsStaticRender = true
  rafId = requestAnimationFrame(() => {
    needsStaticRender = false
    if (!stopped) renderOnce(0)
  })
}

function animate(now: number) {
  if (stopped) return
  rafId = requestAnimationFrame(animate)
  if (document.hidden) {
    lastTs = now
    return
  }
  // 限帧：HMI 触摸屏约 24fps、桌面约 30fps，显著降低 RK3588 CPU/GPU 占用
  const minIntervalMs = props.theme === 'web' ? 32 : 40
  if (lastRenderMs && now - lastRenderMs < minIntervalMs) return
  lastRenderMs = now
  const dt = lastTs ? Math.min(0.08, (now - lastTs) / 1000) : 0.033
  lastTs = now
  renderOnce(dt)
}

function resize() {
  const host = hostEl.value
  if (!host || !renderer || !camera) return
  const w = Math.max(300, host.clientWidth)
  const h = Math.max(320, host.clientHeight)
  camera.aspect = w / h
  camera.updateProjectionMatrix()
  renderer.setSize(w, h, false)
  scheduleStaticRender()
}

async function boot() {
  const host = hostEl.value
  if (!host) return
  reducedMotion = Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches)
  scene = new THREE.Scene()
  camera = new THREE.PerspectiveCamera(42, 1, 0.05, 120)
  try {
    renderer = new THREE.WebGLRenderer({ antialias: !reducedMotion, powerPreference: 'default' })
  } catch {
    note.value = '当前环境未启用 WebGL，右侧参数与标定控制仍可正常操作'
    return
  }
  const dprCap = props.theme === 'web' ? 2 : 1.5
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, reducedMotion ? 1 : dprCap))
  renderer.outputColorSpace = THREE.SRGBColorSpace
  host.insertBefore(renderer.domElement, host.firstChild)

  controls = new OrbitControls(camera, renderer.domElement)
  controls.enableDamping = !reducedMotion
  controls.dampingFactor = 0.08
  controls.maxPolarAngle = Math.PI * 0.49
  controls.minDistance = 2.2
  controls.maxDistance = 12
  controls.addEventListener('start', () => {
    userDragged = true
  })
  controls.addEventListener('change', () => {
    scheduleStaticRender()
  })

  scene.add(new THREE.AmbientLight(0xffffff, 0.85))
  const keyLight = new THREE.DirectionalLight(0xffffff, 1.35)
  keyLight.position.set(5, 9, 6)
  scene.add(keyLight)
  const fillLight = new THREE.DirectionalLight(0x9ec5ff, 0.45)
  fillLight.position.set(-5, 4, -5)
  scene.add(fillLight)

  rigGroup = new THREE.Group()
  scene.add(rigGroup)
  rigOverlayGroup = new THREE.Group()
  rigGroup.add(rigOverlayGroup)
  overlayGroup = new THREE.Group()
  scene.add(overlayGroup)

  updateThemeScene()
  setCameraPreset('auto')
  camera.position.copy(camGoalPos)
  controls.target.copy(camGoalTarget)
  controls.update()

  resize()
  observer = new ResizeObserver(resize)
  observer.observe(host)

  try {
    const model = await loadVehicleModel()
    if (stopped) {
      disposeVehicle(model.root)
      return
    }
    vehicle = model
    const zMid = (model.loadWheelZ + model.driveWheelZ) / 2
    model.root.position.set(0, -model.bounds.min.y, -zMid)
    rigGroup.add(model.root)

    // 缓存活动部件初始位姿
    if (model.parts.driveWheel) driveWheelOrigRotY = model.parts.driveWheel.rotation.y
    for (const fk of model.parts.forks) forkOrigPos.set(fk, fk.position.clone())
    if (model.parts.mastInner) mastOrigY = model.parts.mastInner.position.y

    if (props.running) resetOriginPose()
    note.value = ''
    applyStepVisuals()
  } catch {
    if (!stopped) note.value = 'r15-forklift.glb 加载失败'
  }
  if (stopped) return

  if (reducedMotion) {
    renderOnce(0)
  } else {
    rafId = requestAnimationFrame(animate)
  }
}

watch(
  () => props.stepId,
  () => {
    if (props.running) {
      resetOriginPose()
    } else {
      clockSec = 0
    }
    applyStepVisuals()
    if (camMode.value === 'auto') setCameraPreset('auto')
    scheduleStaticRender()
  }
)

watch(
  () => props.running,
  (run) => {
    if (run) {
      resetOriginPose()
    } else {
      originPose = null
      lastPoseThDeg = null
      unwrappedYawRad = 0
      clockSec = 0
    }
    scheduleStaticRender()
  }
)

watch(
  () => [props.subPhase, props.progressPct, props.countdownSec, props.calloutLines, props.pose, props.steerAngleDeg, props.forkHeightMm, props.forkCurDisMm],
  () => {
    scheduleStaticRender()
  }
)

watch(
  () => props.theme,
  () => {
    updateThemeScene()
  }
)

onMounted(() => {
  void boot()
})

onBeforeUnmount(() => {
  stopped = true
  cancelAnimationFrame(rafId)
  observer?.disconnect()
  clearHighlights()
  controls?.dispose()
  if (rigOverlayGroup) disposeObj(rigOverlayGroup)
  if (overlayGroup) disposeObj(overlayGroup)
  if (floorGrid) disposeObj(floorGrid)
  if (vehicle) disposeVehicle(vehicle.root)
  vehicle = null
  if (renderer) {
    renderer.dispose()
    renderer.domElement.remove()
    renderer = null
  }
})
</script>

<style scoped>
.cal-3d-stage {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 400px;
  overflow: hidden;
  user-select: none;
}

.cal-3d-stage :deep(canvas) {
  display: block;
  width: 100%;
  height: 100%;
  cursor: grab;
  touch-action: none;
}

.cal-3d-stage :deep(canvas:active) {
  cursor: grabbing;
}

.stage-top-left {
  position: absolute;
  top: 14px;
  left: 14px;
  right: 210px;
  z-index: 4;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  pointer-events: none;
}

.stage-card {
  display: inline-flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 14px;
  border-radius: 12px;
  background: rgba(10, 16, 20, 0.78);
  border: 1px solid rgba(255, 255, 255, 0.14);
  color: #f8fafc;
  backdrop-filter: blur(8px);
  max-width: 100%;
}

.theme-hmi-light .stage-card {
  background: rgba(255, 255, 255, 0.88);
  border-color: rgba(15, 29, 54, 0.14);
  color: #0f172a;
}

.stage-card-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.stage-pill {
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 700;
  background: #2563eb;
  color: #ffffff;
}

.stage-pill.running {
  background: #16a34a;
}

.theme-web .stage-pill {
  background: #b6ff3b;
  color: #071009;
}

.stage-step-name {
  font-size: 15px;
  font-weight: 800;
}

.stage-step-desc {
  margin: 0;
  font-size: 12px;
  opacity: 0.82;
  line-height: 1.4;
}

.stage-top-right {
  position: absolute;
  top: 14px;
  right: 14px;
  z-index: 5;
  display: flex;
  gap: 6px;
}

.cam-btn {
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.2);
  background: rgba(10, 16, 20, 0.72);
  color: #f1f5f9;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  backdrop-filter: blur(6px);
}

.theme-hmi-light .cam-btn {
  background: rgba(255, 255, 255, 0.88);
  border-color: rgba(15, 29, 54, 0.16);
  color: #1e293b;
}

.cam-btn.on {
  border-color: #38bdf8;
  color: #38bdf8;
}

.theme-web .cam-btn.on {
  border-color: #b6ff3b;
  color: #b6ff3b;
}

.theme-hmi-light .cam-btn.on {
  border-color: #1d4ed8;
  color: #1d4ed8;
  background: rgba(29, 78, 216, 0.08);
}

.callout-badge {
  pointer-events: none;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 7px 12px;
  border-radius: 10px;
  background: rgba(7, 13, 10, 0.9);
  border: 1.5px solid #b6ff3b;
  color: #f8fafc;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.32);
  white-space: nowrap;
}

.theme-hmi-light .callout-badge {
  background: rgba(255, 255, 255, 0.96);
  border-color: #1d4ed8;
  color: #0f172a;
}

.theme-hmi-dark .callout-badge {
  background: rgba(15, 23, 42, 0.92);
  border-color: #38bdf8;
  color: #f1f5f9;
}

.callout-badge.warn {
  border-color: #f59e0b;
}

.callout-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #b6ff3b;
  flex-shrink: 0;
}

.theme-hmi-light .callout-dot {
  background: #1d4ed8;
}

.theme-hmi-dark .callout-dot {
  background: #38bdf8;
}

.callout-badge.warn .callout-dot {
  background: #f59e0b;
}

.callout-lines {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.voice-pill {
  position: absolute;
  left: 50%;
  bottom: 54px;
  transform: translateX(-50%);
  z-index: 6;
  max-width: calc(100% - 28px);
  padding: 8px 14px;
  border-radius: 999px;
  background: rgba(12, 22, 34, 0.88);
  border: 1px solid #38bdf8;
  color: #f8fafc;
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
  font-weight: 700;
  backdrop-filter: blur(8px);
}

.theme-hmi-light .voice-pill {
  background: rgba(255, 255, 255, 0.95);
  border-color: #0284c7;
  color: #0f172a;
}

.voice-bars {
  display: inline-flex;
  align-items: flex-end;
  gap: 2px;
  height: 14px;
}

.voice-bars i {
  width: 3px;
  height: 14px;
  border-radius: 2px;
  background: #38bdf8;
  transform-origin: bottom;
  animation: calEq 0.7s ease-in-out infinite;
}

.voice-bars i.b2 {
  animation-delay: 0.15s;
}
.voice-bars i.b3 {
  animation-delay: 0.3s;
}

@keyframes calEq {
  0%,
  100% {
    transform: scaleY(0.32);
  }
  50% {
    transform: scaleY(1);
  }
}

.stage-bottom {
  position: absolute;
  left: 14px;
  right: 14px;
  bottom: 12px;
  z-index: 4;
  display: flex;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  pointer-events: none;
}

.bottom-chip {
  padding: 5px 10px;
  border-radius: 8px;
  font-size: 12px;
  background: rgba(10, 16, 20, 0.74);
  color: #e2e8f0;
  backdrop-filter: blur(6px);
}

.theme-hmi-light .bottom-chip {
  background: rgba(255, 255, 255, 0.88);
  color: #334155;
  border: 1px solid rgba(15, 29, 54, 0.1);
}

.bottom-chip.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-variant-numeric: tabular-nums;
}

.stage-note {
  position: absolute;
  inset: 0;
  z-index: 3;
  display: grid;
  place-items: center;
  padding: 24px;
  text-align: center;
  font-size: 13px;
  color: #94a3b8;
  pointer-events: none;
}
</style>
