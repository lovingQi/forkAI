<template>
  <div class="cal-2d-stage" :class="`theme-${theme}`" data-testid="calibration-2d-stage">
    <!-- 左上角步骤与稳定参数 HUD（不随车体抖动） -->
    <div class="stage-top-left">
      <div class="stage-card">
        <div class="stage-card-head">
          <span class="stage-pill" :class="{ running }">
            {{ running ? `正在标定 ${runIndexText}` : '动作示意' }}
          </span>
          <strong class="stage-step-name">{{ stepTitle }}</strong>
        </div>
        <p v-if="stepSummary" class="stage-step-desc">{{ stepSummary }}</p>
      </div>

      <div
        v-if="calloutLines.length"
        class="param-hud"
        :class="{ warn: isWait60 }"
        data-testid="calibration-3d-callout"
      >
        <span class="hud-dot" />
        <div class="hud-lines">
          <div v-for="(line, i) in calloutLines" :key="i" class="hud-line">{{ line }}</div>
        </div>
      </div>
    </div>

    <!-- 右上角实时运行/预览模式标识 -->
    <div class="stage-top-right">
      <span class="mode-badge" :class="{ live: running }">
        {{ running ? '实时遥测同步' : '轻量 2D 示意' }}
      </span>
    </div>

    <!-- 纯矢量 SVG 舞台（零 WebGL，RK3588 车载屏流畅运行） -->
    <svg class="stage-svg" viewBox="-260 -190 520 380" preserveAspectRatio="xMidYMid meet" aria-hidden="true">
      <defs>
        <pattern id="cal2d-grid" width="32" height="32" patternUnits="userSpaceOnUse">
          <path d="M 32 0 L 0 0 0 32" fill="none" class="grid-line" stroke-width="0.8" />
        </pattern>
      </defs>

      <!-- 地面网格 -->
      <rect x="-260" y="-190" width="520" height="380" fill="url(#cal2d-grid)" />

      <!-- 世界坐标系下的场地参考线（不随车体移动） -->
      <g class="world-overlays">
        <!-- 直线往返轨道 -->
        <template v-if="showStraightTrack">
          <line x1="-185" y1="0" x2="185" y2="0" class="track-line" stroke-dasharray="10 7" />
          <polygon points="190,0 179,-5 179,5" class="track-arrow" />
          <polygon points="-190,0 -179,-5 -179,5" class="track-arrow" />
          <template v-if="stepId === 'CalWheelRadius'">
            <line x1="-90" y1="54" x2="90" y2="54" class="ruler-info" />
            <line x1="-90" y1="66" x2="80" y2="66" class="ruler-warn" />
          </template>
        </template>

        <!-- 原地旋转地面圆环 -->
        <template v-if="showRotationRing">
          <circle cx="0" cy="0" r="108" class="rot-ring" />
          <circle v-if="stepId === 'CalWheelLimit'" cx="0" cy="0" r="120" class="wait-ring" :style="{ opacity: waitOpacity }" />
        </template>

        <!-- 三面墙标定区 -->
        <template v-if="showWalls">
          <path d="M 155 -118 L 155 118" class="wall-line" />
          <path d="M -95 -118 L 155 -118" class="wall-line" />
          <path d="M -95 118 L 155 118" class="wall-line" />
          <text x="164" y="4" class="wall-txt">墙面</text>
        </template>
      </g>

      <!-- 车体局部坐标系（俯视图：+X 朝右为车头/舵轮，-X 朝左为货叉；随真实位姿或预览动画平移+旋转） -->
      <g :transform="`translate(${vehX.toFixed(1)}, ${vehY.toFixed(1)}) rotate(${vehRotDeg.toFixed(1)})`">
        <!-- 2D 激光扇面（固定于车体） -->
        <path
          v-if="showWalls"
          d="M 48 0 L 148 -78 A 120 120 0 0 1 148 78 Z"
          class="laser-fan"
        />

        <!-- 3D 激光射线（固定于车体） -->
        <g v-if="showLidar3dRays" class="lidar3d-rays">
          <line
            v-for="ray in lidarRays"
            :key="ray.i"
            x1="12"
            y1="0"
            :x2="ray.x"
            :y2="ray.y"
          />
        </g>

        <!-- 轴距标尺线（绑定车体坐标系，随车同步旋转） -->
        <g v-if="stepId === 'CalWheelBase' || stepId === 'CalWheelBaseHigh'" class="wheelbase-ruler">
          <line x1="-54" y1="54" x2="36" y2="54" />
          <line x1="-54" y1="45" x2="-54" y2="63" />
          <line x1="36" y1="45" x2="36" y2="63" />
          <line x1="-54" y1="24" x2="-54" y2="45" stroke-dasharray="3 3" opacity="0.55" />
          <line x1="36" y1="10" x2="36" y2="45" stroke-dasharray="3 3" opacity="0.55" />
        </g>

        <!-- 货叉伸缩行程标尺（绑定车体） -->
        <g v-if="stepId === 'CalFork'" class="fork-ruler">
          <line x1="-68" y1="-44" x2="-128" y2="-44" />
          <line x1="-68" y1="-51" x2="-68" y2="-37" />
          <line x1="-128" y1="-51" x2="-128" y2="-37" />
        </g>

        <!-- 货叉双臂（随真实伸出量 / 预览动画平移） -->
        <g :transform="`translate(${(-forkExtendPx).toFixed(1)}, 0)`">
          <rect
            x="-84"
            y="-22"
            width="64"
            height="10"
            rx="3"
            class="fork-arm"
            :class="{ hl: highlightFork }"
          />
          <rect
            x="-84"
            y="12"
            width="64"
            height="10"
            rx="3"
            class="fork-arm"
            :class="{ hl: highlightFork }"
          />
          <!-- 门架横梁 -->
          <rect
            x="-24"
            y="-27"
            width="8"
            height="54"
            rx="2"
            class="mast-bar"
            :class="{ hl: highlightFork }"
          />
        </g>

        <!-- 前负载轮（左/右） -->
        <rect x="-62" y="-25" width="16" height="6" rx="2" class="load-wheel" :class="{ hl: highlightLoadWheel }" />
        <rect x="-62" y="19" width="16" height="6" rx="2" class="load-wheel" :class="{ hl: highlightLoadWheel }" />

        <!-- 叉车车体底盘（+X 车头） -->
        <rect x="-18" y="-28" width="74" height="56" rx="12" class="body-shell" />
        <rect x="6" y="-20" width="38" height="40" rx="7" class="body-cab" />
        <!-- 车头朝向箭头 -->
        <polygon points="52,0 44,-5 44,5" class="heading-tip" />

        <!-- 驱动舵轮（实时转角 steerDeg） -->
        <g :transform="`translate(36, 0) rotate(${(-steerDeg).toFixed(1)})`">
          <rect x="-12" y="-6" width="24" height="12" rx="4" class="drive-wheel" :class="{ hl: highlightDriveWheel }" />
          <line x1="0" y1="0" x2="15" y2="0" class="steer-axis" />
        </g>

        <!-- 2D 主激光（车头） -->
        <circle cx="50" cy="0" r="6" class="sensor-dot" :class="{ hl: highlightLaser2d }" />

        <!-- 3D Mid-360 激光（车顶） -->
        <circle cx="12" cy="0" r="8" class="sensor-dot lidar3d" :class="{ hl: highlightLidar3d }" />
      </g>

      <!-- 高位轴距 / 货叉升起辅助高度条 -->
      <g v-if="stepId === 'CalWheelBaseHigh'" transform="translate(212, -55)">
        <rect x="-16" y="-8" width="32" height="118" rx="8" class="lift-box" />
        <rect x="-4" y="6" width="8" height="84" rx="4" class="lift-track" />
        <rect x="-4" :y="90 - liftBarPx" width="8" :height="liftBarPx" rx="4" class="lift-fill" />
        <text x="0" y="104" text-anchor="middle" class="lift-txt">叉高</text>
      </g>
    </svg>

    <!-- 语音播报胶囊 -->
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
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { CalibrationStageTheme } from './CalibrationVehicle3D.vue'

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
    theme: 'hmi-light',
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

const vehX = ref(0)
const vehY = ref(0)
const vehRotDeg = ref(0)
const steerDeg = ref(0)
const forkExtendPx = ref(0)
const liftBarPx = ref(12)
const waitOpacity = ref(0)

const isWait60 = computed(() => props.stepId === 'CalWheelLimit' && (props.subPhase === 'wait_60s' || props.countdownSec > 0))
const showStraightTrack = computed(() =>
  ['CalWheelZero', 'CalWheelRadius', 'CalLidar3dYaw', 'CalLidar3dSe2', 'CalLaserYaw'].includes(props.stepId)
)
const showRotationRing = computed(() =>
  ['CalWheelBase', 'CalWheelBaseHigh', 'CalWheelLimit', 'CalLidar3dSe2', 'CalLaserX', 'CalResetLocation'].includes(props.stepId)
)
const showWalls = computed(() => ['CalResetLocation', 'CalLaserYaw', 'CalLaserX'].includes(props.stepId))
const showLidar3dRays = computed(() => ['CalLidar3dYaw', 'CalLidar3dSe2'].includes(props.stepId))

const highlightDriveWheel = computed(() =>
  ['CalWheelZero', 'CalWheelRadius', 'CalWheelBase', 'CalWheelBaseHigh', 'CalWheelLimit'].includes(props.stepId)
)
const highlightLoadWheel = computed(() => ['CalWheelBase', 'CalWheelBaseHigh'].includes(props.stepId))
const highlightLaser2d = computed(() => ['CalResetLocation', 'CalLaserYaw', 'CalLaserX'].includes(props.stepId))
const highlightLidar3d = computed(() => ['CalLidar3dYaw', 'CalLidar3dSe2'].includes(props.stepId))
const highlightFork = computed(() => ['CalFork', 'CalWheelBaseHigh'].includes(props.stepId))

const lidarRays = Array.from({ length: 12 }, (_, i) => {
  const a = (i / 12) * Math.PI * 2
  return { i, x: +(12 + Math.cos(a) * 86).toFixed(1), y: +(Math.sin(a) * 86).toFixed(1) }
})

// 真车运行态参考原点（进入 running 或切步时锁定）
let originPose: [number, number, number] | null = null
let lastPoseThDeg: number | null = null
let unwrappedYawDeg = 0
let clockSec = 0
let timer: ReturnType<typeof setInterval> | null = null
let reducedMotion = false

function normDeg(deg: number): number {
  let d = deg
  while (d > 180) d -= 360
  while (d < -180) d += 360
  return d
}

function resetOriginPose() {
  const p = props.pose || [0, 0, 0]
  originPose = [Number(p[0]) || 0, Number(p[1]) || 0, Number(p[2]) || 0]
  lastPoseThDeg = originPose[2]
  unwrappedYawDeg = 0
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, v))
}

function smoothStep(t: number): number {
  const c = clamp(t, 0, 1)
  return c * c * (3 - 2 * c)
}

function tick() {
  const dt = 0.066 // ~15fps，足够顺滑且几乎零 CPU 占用
  clockSec += dt

  if (props.running) {
    if (!originPose) resetOriginPose()
    const [ox, oy, oth] = originPose!
    const p = props.pose || [0, 0, 0]
    const cx = Number(p[0]) || 0
    const cy = Number(p[1]) || 0
    const cth = Number(p[2]) || 0

    if (lastPoseThDeg !== null) {
      unwrappedYawDeg += normDeg(cth - lastPoseThDeg)
    }
    lastPoseThDeg = cth

    // 将世界坐标增量旋回起点的车体局部坐标（fwd: +X，lat: +Y）
    const rad = (oth * Math.PI) / 180
    const dx = cx - ox
    const dy = cy - oy
    const localFwdMm = Math.cos(rad) * dx + Math.sin(rad) * dy
    const localLatMm = -Math.sin(rad) * dx + Math.cos(rad) * dy

    // 4000mm 映射到 ~125px，安全限幅在舞台内
    const pxScale = props.stepId === 'CalWheelRadius' ? 0.08 : 0.035
    const targetX = clamp(localFwdMm * pxScale, -130, 130)
    const targetY = clamp(-localLatMm * pxScale, -75, 75)
    // SVG 坐标系 Y 向下，车体逆时针正角在 SVG 中对应负角度
    const targetRot = -unwrappedYawDeg
    const targetSteer = props.steerAngleDeg != null && Number.isFinite(props.steerAngleDeg) ? props.steerAngleDeg : 0
    const targetForkPx =
      props.forkCurDisMm != null && Number.isFinite(props.forkCurDisMm)
        ? clamp((props.forkCurDisMm / 650) * 46, 0, 46)
        : 0
    const targetLiftPx =
      props.forkHeightMm != null && Number.isFinite(props.forkHeightMm)
        ? clamp(((props.forkHeightMm - 75) / 160) * 76 + 8, 8, 84)
        : 12

    vehX.value += (targetX - vehX.value) * 0.32
    vehY.value += (targetY - vehY.value) * 0.32
    vehRotDeg.value += (targetRot - vehRotDeg.value) * 0.32
    steerDeg.value += (targetSteer - steerDeg.value) * 0.35
    forkExtendPx.value += (targetForkPx - forkExtendPx.value) * 0.35
    liftBarPx.value += (targetLiftPx - liftBarPx.value) * 0.3
    waitOpacity.value = isWait60.value ? 0.45 + 0.35 * Math.sin(clockSec * 2.6) : 0
    return
  }

  // 待机预览态：柔和慢速示意动画（易看清动作与数字）
  if (reducedMotion) {
    vehX.value = 0
    vehY.value = 0
    vehRotDeg.value = 0
    steerDeg.value = props.stepId === 'CalWheelBase' || props.stepId === 'CalWheelBaseHigh' ? 90 : 0
    forkExtendPx.value = props.stepId === 'CalFork' ? 28 : 0
    liftBarPx.value = props.stepId === 'CalWheelBaseHigh' ? 68 : 12
    waitOpacity.value = 0
    return
  }

  const step = props.stepId
  let x = 0
  let y = 0
  let rot = 0
  let steer = 0
  let forkPx = 0
  let liftPx = 12
  let wOp = 0

  if (step === 'CalWheelZero' || step === 'CalWheelRadius' || step === 'CalLidar3dYaw') {
    const cycle = 11.0
    const u = (clockSec % cycle) / cycle
    const amp = step === 'CalWheelRadius' ? 62 : 108
    // 慢速前进 → 短暂停顿 → 慢速后退 → 短暂停顿
    if (u < 0.38) x = smoothStep(u / 0.38) * amp
    else if (u < 0.5) x = amp
    else if (u < 0.88) x = (1 - smoothStep((u - 0.5) / 0.38)) * amp
    else x = 0
    x -= amp * 0.5
    if (step === 'CalWheelZero') steer = Math.sin(u * Math.PI * 2) * 5
  } else if (step === 'CalWheelBase') {
    const cycle = 13.0
    const u = (clockSec % cycle) / cycle
    steer = 90
    rot = -u * 360
  } else if (step === 'CalWheelBaseHigh') {
    const cycle = 15.0
    const u = (clockSec % cycle) / cycle
    if (u < 0.2) {
      liftPx = 12 + smoothStep(u / 0.2) * 68
    } else if (u < 0.8) {
      liftPx = 80
      steer = 90
      rot = -((u - 0.2) / 0.6) * 360
    } else {
      liftPx = 80 - smoothStep((u - 0.8) / 0.2) * 68
    }
  } else if (step === 'CalWheelLimit') {
    const cycle = 14.0
    const u = (clockSec % cycle) / cycle
    if (u < 0.3) {
      steer = 90
      rot = -smoothStep(u / 0.3) * 180
    } else if (u < 0.68) {
      rot = -180
      wOp = 0.4 + 0.35 * Math.sin(clockSec * 2.5)
    } else {
      steer = -90
      rot = -180 + smoothStep((u - 0.68) / 0.32) * 180
    }
  } else if (step === 'CalResetLocation' || step === 'CalLaserX') {
    const cycle = 11.0
    const u = (clockSec % cycle) / cycle
    steer = 90
    rot = u < 0.72 ? -smoothStep(u / 0.72) * 180 : -180
  } else if (step === 'CalLaserYaw') {
    const cycle = 10.0
    const u = (clockSec % cycle) / cycle
    x = u < 0.72 ? -55 + smoothStep(u / 0.72) * 115 : 60
  } else if (step === 'CalLidar3dSe2') {
    const cycle = 16.0
    const u = (clockSec % cycle) / cycle
    if (u < 0.5) {
      const s = u / 0.5
      x = Math.sin(s * Math.PI * 2) * 78
    } else {
      steer = 90
      rot = -((u - 0.5) / 0.5) * 360
    }
  } else if (step === 'CalFork') {
    const cycle = 9.0
    const u = (clockSec % cycle) / cycle
    if (u < 0.4) forkPx = smoothStep(u / 0.4) * 44
    else if (u < 0.55) forkPx = 44
    else if (u < 0.9) forkPx = (1 - smoothStep((u - 0.55) / 0.35)) * 44
    else forkPx = 0
  }

  vehX.value = x
  vehY.value = y
  vehRotDeg.value = rot
  steerDeg.value = steer
  forkExtendPx.value = forkPx
  liftBarPx.value = liftPx
  waitOpacity.value = wOp
}

watch(
  () => [props.running, props.stepId],
  ([run], [prevRun]) => {
    if (run) {
      if (!prevRun || originPose === null) resetOriginPose()
      else resetOriginPose()
    } else {
      originPose = null
      lastPoseThDeg = null
      unwrappedYawDeg = 0
      clockSec = 0
    }
  }
)

onMounted(() => {
  reducedMotion = Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches)
  if (props.running) resetOriginPose()
  tick()
  timer = setInterval(tick, 66)
})

onBeforeUnmount(() => {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
})
</script>

<style scoped>
.cal-2d-stage {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 360px;
  overflow: hidden;
  user-select: none;
  --s-bg: #e8eff8;
  --s-grid: rgba(100, 124, 158, 0.22);
  --s-accent: #1d4ed8;
  --s-warn: #d97706;
  --s-info: #0284c7;
  --s-body: #334155;
  --s-cab: #1e293b;
  --s-fork: #64748b;
  --s-text: #0f172a;
  background: var(--s-bg);
}

.cal-2d-stage.theme-hmi-dark {
  --s-bg: #0b1220;
  --s-grid: rgba(148, 163, 184, 0.14);
  --s-accent: #38bdf8;
  --s-warn: #fbbf24;
  --s-info: #38bdf8;
  --s-body: #334155;
  --s-cab: #475569;
  --s-fork: #94a3b8;
  --s-text: #f1f5f9;
}

.cal-2d-stage.theme-web {
  --s-bg: #080e0a;
  --s-grid: rgba(182, 255, 59, 0.1);
  --s-accent: #b6ff3b;
  --s-warn: #f5b942;
  --s-info: #38bdf8;
  --s-body: #25332a;
  --s-cab: #35493b;
  --s-fork: #8ea396;
  --s-text: #eaf5e6;
}

.stage-svg {
  display: block;
  width: 100%;
  height: 100%;
}

.grid-line {
  stroke: var(--s-grid);
}

.track-line {
  stroke: var(--s-accent);
  stroke-width: 2.2;
  opacity: 0.72;
}

.track-arrow {
  fill: var(--s-accent);
  opacity: 0.8;
}

.ruler-info {
  stroke: var(--s-info);
  stroke-width: 3;
}

.ruler-warn {
  stroke: var(--s-warn);
  stroke-width: 3;
}

.rot-ring {
  fill: none;
  stroke: var(--s-accent);
  stroke-width: 2.5;
  opacity: 0.4;
}

.wait-ring {
  fill: none;
  stroke: var(--s-warn);
  stroke-width: 5;
}

.wall-line {
  fill: none;
  stroke: var(--s-warn);
  stroke-width: 3.5;
  opacity: 0.82;
}

.wall-txt {
  fill: var(--s-warn);
  font-size: 12px;
  font-weight: 700;
}

.laser-fan {
  fill: var(--s-info);
  opacity: 0.2;
}

.lidar3d-rays line {
  stroke: var(--s-info);
  stroke-width: 1.4;
  opacity: 0.42;
}

.wheelbase-ruler line {
  stroke: var(--s-accent);
  stroke-width: 2.6;
}

.fork-ruler line {
  stroke: var(--s-warn);
  stroke-width: 2.6;
}

.body-shell {
  fill: var(--s-body);
  stroke: rgba(255, 255, 255, 0.24);
  stroke-width: 1.6;
}

.body-cab {
  fill: var(--s-cab);
}

.heading-tip {
  fill: var(--s-accent);
}

.fork-arm,
.mast-bar {
  fill: var(--s-fork);
}

.fork-arm.hl,
.mast-bar.hl {
  fill: var(--s-warn);
}

.load-wheel {
  fill: #475569;
}

.load-wheel.hl {
  fill: var(--s-accent);
}

.drive-wheel {
  fill: #0f172a;
  stroke: rgba(255, 255, 255, 0.45);
  stroke-width: 1.4;
}

.drive-wheel.hl {
  fill: var(--s-accent);
  stroke: #ffffff;
}

.steer-axis {
  stroke: #ffffff;
  stroke-width: 2;
}

.sensor-dot {
  fill: #64748b;
  stroke: rgba(255, 255, 255, 0.5);
  stroke-width: 1.4;
}

.sensor-dot.hl {
  fill: var(--s-info);
  stroke: #ffffff;
}

.lift-box {
  fill: rgba(15, 23, 42, 0.16);
  stroke: var(--s-grid);
}

.lift-track {
  fill: rgba(148, 163, 184, 0.35);
}

.lift-fill {
  fill: var(--s-warn);
}

.lift-txt {
  fill: var(--s-text);
  font-size: 11px;
  font-weight: 700;
}

.stage-top-left {
  position: absolute;
  top: 12px;
  left: 12px;
  right: 150px;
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
  background: rgba(15, 23, 42, 0.84);
  border: 1px solid rgba(255, 255, 255, 0.14);
  color: #f8fafc;
  max-width: 100%;
}

.theme-hmi-light .stage-card {
  background: rgba(255, 255, 255, 0.94);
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

.stage-step-name {
  font-size: 15px;
  font-weight: 800;
}

.stage-step-desc {
  margin: 0;
  font-size: 12px;
  opacity: 0.84;
  line-height: 1.4;
}

.param-hud {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 7px 12px;
  border-radius: 10px;
  background: rgba(15, 23, 42, 0.9);
  border: 1.5px solid #38bdf8;
  color: #f8fafc;
}

.theme-hmi-light .param-hud {
  background: rgba(255, 255, 255, 0.96);
  border-color: #1d4ed8;
  color: #0f172a;
}

.param-hud.warn {
  border-color: #f59e0b;
}

.hud-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #38bdf8;
  flex-shrink: 0;
}

.theme-hmi-light .hud-dot {
  background: #1d4ed8;
}

.param-hud.warn .hud-dot {
  background: #f59e0b;
}

.hud-lines {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 13px;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
}

.stage-top-right {
  position: absolute;
  top: 12px;
  right: 12px;
  z-index: 4;
  pointer-events: none;
}

.mode-badge {
  display: inline-flex;
  align-items: center;
  padding: 5px 10px;
  border-radius: 8px;
  font-size: 12px;
  font-weight: 700;
  background: rgba(15, 23, 42, 0.78);
  color: #e2e8f0;
  border: 1px solid rgba(255, 255, 255, 0.16);
}

.theme-hmi-light .mode-badge {
  background: rgba(255, 255, 255, 0.92);
  color: #334155;
  border-color: rgba(15, 29, 54, 0.14);
}

.mode-badge.live {
  border-color: #16a34a;
  color: #16a34a;
}

.voice-pill {
  position: absolute;
  left: 50%;
  bottom: 52px;
  transform: translateX(-50%);
  z-index: 6;
  max-width: calc(100% - 24px);
  padding: 8px 14px;
  border-radius: 999px;
  background: rgba(12, 22, 34, 0.9);
  border: 1px solid #38bdf8;
  color: #f8fafc;
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-size: 13px;
  font-weight: 700;
}

.theme-hmi-light .voice-pill {
  background: rgba(255, 255, 255, 0.96);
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
  animation: cal2dEq 0.8s ease-in-out infinite;
}

.voice-bars i.b2 {
  animation-delay: 0.18s;
}

.voice-bars i.b3 {
  animation-delay: 0.36s;
}

@keyframes cal2dEq {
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
  left: 12px;
  right: 12px;
  bottom: 10px;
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
  background: rgba(15, 23, 42, 0.78);
  color: #e2e8f0;
}

.theme-hmi-light .bottom-chip {
  background: rgba(255, 255, 255, 0.92);
  color: #334155;
  border: 1px solid rgba(15, 29, 54, 0.1);
}

.bottom-chip.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-variant-numeric: tabular-nums;
}
</style>
