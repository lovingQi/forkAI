<template>
  <div data-testid="hmi-drive-cluster" class="drive-cluster" :class="{ offline: !online }">
    <!-- 左仪表：当前车速（中零对称双向刻度弧：左倒车负速 ← 0 → 右前进正速） -->
    <div data-testid="hmi-speed-gauge" class="dial-pane speed-pane">
      <div class="dial-head">
        <span class="dial-label">当前车速</span>
        <span class="dir-chip" :class="gear.tone">{{ gear.label }}</span>
      </div>

      <div class="speed-body">
        <svg class="speed-svg" viewBox="0 0 164 86" aria-hidden="true">
          <!-- 背景弧与中零对称刻度（-105° 倒车最大 ~ 0° 静止 ~ +105° 前进最大） -->
          <path :d="SPEED_ARC_PATH" class="arc-track" />
          <g class="arc-ticks">
            <line
              v-for="(tk, i) in SPEED_TICKS"
              :key="i"
              :x1="tk.x1"
              :y1="tk.y1"
              :x2="tk.x2"
              :y2="tk.y2"
              :class="{ major: tk.major, zero: tk.zero }"
            />
          </g>
          <!-- 双向速度高亮弧（正速向右顺时针填充，负速向左逆时针填充） -->
          <path
            v-if="speedActivePath"
            :d="speedActivePath"
            class="arc-fill"
            :class="gear.tone"
          />
          <!-- 指针端点（静止停在 0 位，行驶移至当前速度弧端） -->
          <circle
            v-if="online"
            :cx="speedTip.x"
            :cy="speedTip.y"
            :r="speedRatio > 0.005 ? 3.8 : 2.8"
            class="arc-tip"
            :class="gear.tone"
          />
          <!-- 对称量程标：-1.5 / 0 / +1.5 -->
          <text x="6" y="83" class="scale-txt">-{{ maxSpeedLabel }}</text>
          <text x="82" y="10" class="scale-txt zero-txt" text-anchor="middle">0</text>
          <text x="158" y="83" class="scale-txt" text-anchor="end">+{{ maxSpeedLabel }}</text>
        </svg>

        <div class="speed-readout hmi-num">
          <strong :class="gear.tone">{{ speedDisplay }}</strong>
          <span class="unit">m/s</span>
        </div>
      </div>
    </div>

    <span class="cluster-divider" aria-hidden="true"></span>

    <!-- 右仪表：舵轮转向角（左正右负 · 180° 对称扇区 + 俯视舵轮联动） -->
    <div data-testid="hmi-steer-gauge" class="dial-pane steer-pane">
      <div class="dial-head">
        <span class="dial-label">舵轮转角</span>
        <span class="dir-chip" :class="steerMeta.tone">{{ steerMeta.label }}</span>
      </div>

      <div class="steer-body">
        <svg class="steer-svg" viewBox="0 0 104 84" aria-hidden="true">
          <!-- 180° 对称转向扇区（-90° 左 ~ 0° 中 ~ +90° 右） -->
          <path d="M 14 54 A 38 38 0 0 1 90 54" class="arc-track thin" />
          <g class="arc-ticks">
            <line x1="52" y1="11" x2="52" y2="17" class="major" />
            <line x1="25.1" y1="27.1" x2="29.4" y2="31.4" />
            <line x1="78.9" y1="27.1" x2="74.6" y2="31.4" />
            <line x1="10" y1="54" x2="16" y2="54" />
            <line x1="88" y1="54" x2="94" y2="54" />
          </g>
          <!-- 活跃偏转弧（左正→向左逆时针填充，右负→向右顺时针填充） -->
          <path
            v-if="steerActivePath"
            :d="steerActivePath"
            class="arc-fill thin"
            :class="steerMeta.tone"
          />
          <!-- 车体直行基准中轴线 -->
          <line x1="52" y1="24" x2="52" y2="76" class="center-axis" />
          <circle cx="52" cy="54" r="20" class="hub-ring" />

          <!-- 俯视可旋转舵轮：左正右负 => SVG 顺时针转角为 -clampedSteer -->
          <g
            class="wheel-group"
            :class="{ dimmed: !hasSteer }"
            :style="{ transform: `rotate(${wheelSvgDeg.toFixed(1)}deg)` }"
          >
            <rect x="44.5" y="34" width="15" height="40" rx="5.5" class="tire-body" />
            <line x1="47.5" y1="43" x2="56.5" y2="43" class="tire-tread" />
            <line x1="47.5" y1="65" x2="56.5" y2="65" class="tire-tread" />
            <path d="M 48.5 39 L 52 35.5 L 55.5 39" class="tire-nose" />
            <circle cx="52" cy="54" r="3" class="tire-axle" />
          </g>

          <text x="12" y="72" class="scale-txt">L</text>
          <text x="92" y="72" class="scale-txt" text-anchor="end">R</text>
        </svg>

        <div class="steer-readout">
          <div class="steer-val hmi-num" :class="steerMeta.tone">
            <strong>{{ steerDisplay }}</strong>
            <span v-if="hasSteer" class="unit">°</span>
          </div>
          <span class="steer-sub">{{ steerSubText }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    /** 车体线速度（mm/s，正前进/负倒车） */
    speedMmps: number
    /** 舵轮实时转向角（度，左正右负；null 表示车端未上报） */
    steerAngle: number | null
    /** 最大标定速度（mm/s，默认 1500 mm/s = 1.5 m/s） */
    maxSpeedMmps?: number
    online?: boolean
  }>(),
  {
    maxSpeedMmps: 1500,
    online: true
  }
)

// ---- 中零双向车速表几何（center 82,66 r=45, -105° 倒车 ~ 0° 静止 ~ +105° 前进） ----
const CX = 82
const CY = 66
const R = 45
const HALF_SWEEP_DEG = 105

function polar(cx: number, cy: number, r: number, degFromTop: number) {
  const rad = ((degFromTop - 90) * Math.PI) / 180
  return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) }
}

const pStart = polar(CX, CY, R, -HALF_SWEEP_DEG)
const pEnd = polar(CX, CY, R, HALF_SWEEP_DEG)
const SPEED_ARC_PATH = `M ${pStart.x.toFixed(1)} ${pStart.y.toFixed(1)} A ${R} ${R} 0 1 1 ${pEnd.x.toFixed(1)} ${pEnd.y.toFixed(1)}`

const SPEED_TICKS = Array.from({ length: 7 }, (_, i) => {
  const deg = -HALF_SWEEP_DEG + (HALF_SWEEP_DEG * 2 * i) / 6
  const zero = i === 3
  const major = i === 0 || i === 3 || i === 6
  const inner = zero ? R - 9.5 : major ? R - 8 : R - 5.5
  const outer = zero ? R + 3.5 : R - 2.5
  const a = polar(CX, CY, inner, deg)
  const b = polar(CX, CY, outer, deg)
  return { x1: a.x.toFixed(1), y1: a.y.toFixed(1), x2: b.x.toFixed(1), y2: b.y.toFixed(1), major, zero }
})

const SPEED_DEADBAND_MMPS = 10

const cleanSpeedMmps = computed(() => {
  if (!props.online || !Number.isFinite(props.speedMmps)) return 0
  return Math.abs(props.speedMmps) < SPEED_DEADBAND_MMPS ? 0 : props.speedMmps
})

const signedSpeedMps = computed(() => cleanSpeedMmps.value / 1000)

const maxSpeedMps = computed(() => {
  const raw = Number(props.maxSpeedMmps)
  if (Number.isFinite(raw) && raw >= 500) return Math.max(1.5, Math.ceil(raw / 500) * 0.5)
  return 1.5
})

const maxSpeedLabel = computed(() => maxSpeedMps.value.toFixed(1))

const signedRatio = computed(() => {
  if (!props.online || cleanSpeedMmps.value === 0) return 0
  return Math.max(-1, Math.min(1, signedSpeedMps.value / maxSpeedMps.value))
})

const speedRatio = computed(() => Math.abs(signedRatio.value))

const speedAngleDeg = computed(() => signedRatio.value * HALF_SWEEP_DEG)

const speedActivePath = computed(() => {
  if (!props.online || speedRatio.value <= 0.005) return ''
  const end = polar(CX, CY, R, speedAngleDeg.value)
  const sweepFlag = speedAngleDeg.value >= 0 ? 1 : 0
  return `M ${CX} ${CY - R} A ${R} ${R} 0 0 ${sweepFlag} ${end.x.toFixed(1)} ${end.y.toFixed(1)}`
})

const speedTip = computed(() => {
  const p = polar(CX, CY, R, speedAngleDeg.value)
  return { x: p.x.toFixed(1), y: p.y.toFixed(1) }
})

const speedDisplay = computed(() => {
  if (!props.online) return '--'
  if (cleanSpeedMmps.value === 0) return '0.00'
  return signedSpeedMps.value.toFixed(2)
})

const gear = computed<{ label: string; tone: 'muted' | 'accent' | 'warn' }>(() => {
  if (!props.online) return { label: '离线', tone: 'muted' }
  if (cleanSpeedMmps.value > 0) return { label: '前进', tone: 'accent' }
  if (cleanSpeedMmps.value < 0) return { label: '倒车', tone: 'warn' }
  return { label: '驻车', tone: 'muted' }
})

// ---- 舵轮转向角几何（左正右负：+deg 逆时针向左，-deg 顺时针向右） ----
const STEER_DEADBAND_DEG = 1.5
const STEER_CX = 52
const STEER_CY = 54
const STEER_R = 38

const hasSteer = computed(() => props.online && props.steerAngle !== null && Number.isFinite(props.steerAngle))

const cleanSteerDeg = computed(() => {
  if (!hasSteer.value || props.steerAngle === null) return 0
  return Math.abs(props.steerAngle) < STEER_DEADBAND_DEG ? 0 : props.steerAngle
})

const clampedSteerDeg = computed(() => Math.max(-90, Math.min(90, cleanSteerDeg.value)))

// 左正右负 → SVG rotate() 为顺时针，故取负号使正角度向左侧偏转
const wheelSvgDeg = computed(() => (hasSteer.value ? -clampedSteerDeg.value : 0))

const steerActivePath = computed(() => {
  if (!hasSteer.value || Math.abs(clampedSteerDeg.value) < STEER_DEADBAND_DEG) return ''
  const svgDeg = -clampedSteerDeg.value
  const end = polar(STEER_CX, STEER_CY, STEER_R, svgDeg)
  const sweepFlag = svgDeg < 0 ? 0 : 1
  return `M ${STEER_CX} ${STEER_CY - STEER_R} A ${STEER_R} ${STEER_R} 0 0 ${sweepFlag} ${end.x.toFixed(1)} ${end.y.toFixed(1)}`
})

const steerDisplay = computed(() => {
  if (!hasSteer.value) return '--'
  return Math.abs(cleanSteerDeg.value).toFixed(1)
})

const steerMeta = computed<{ label: string; tone: 'muted' | 'accent' | 'ok' | 'warn' }>(() => {
  if (!props.online) return { label: '离线', tone: 'muted' }
  if (!hasSteer.value) return { label: '未上报', tone: 'muted' }
  if (cleanSteerDeg.value > 0) return { label: '左转', tone: 'accent' }
  if (cleanSteerDeg.value < 0) return { label: '右转', tone: 'warn' }
  return { label: '直行', tone: 'ok' }
})

const steerSubText = computed(() => {
  if (!props.online) return '车端离线'
  if (!hasSteer.value) return '等待反馈'
  if (cleanSteerDeg.value > 0) return '左偏 (+)'
  if (cleanSteerDeg.value < 0) return '右偏 (-)'
  return '居中回正'
})
</script>

<style scoped>
.drive-cluster {
  height: 126px;
  flex-shrink: 0;
  border-radius: 16px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer);
  display: grid;
  grid-template-columns: minmax(0, 1fr) 1px minmax(0, 1fr);
  align-items: stretch;
  overflow: hidden;
}

.drive-cluster.offline {
  opacity: 0.78;
}

.cluster-divider {
  margin: 14px 0;
  background: var(--hmi-line);
}

.dial-pane {
  padding: 10px 12px 8px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-width: 0;
}

.dial-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.dial-label {
  font-size: 13px;
  font-weight: 700;
  color: var(--hmi-muted);
  white-space: nowrap;
}

.dir-chip {
  height: 22px;
  padding: 0 8px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  white-space: nowrap;
}

.dir-chip.muted {
  background: var(--hmi-surface-inset);
  color: var(--hmi-muted);
}

.dir-chip.accent {
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
}

.dir-chip.ok {
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
}

.dir-chip.warn {
  background: var(--hmi-warn-soft);
  color: var(--hmi-warn);
}

/* 左：车速半圆表 */
.speed-body {
  position: relative;
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
}

.speed-svg {
  width: 100%;
  max-width: 164px;
  height: 82px;
  display: block;
}

.speed-readout {
  position: absolute;
  left: 50%;
  bottom: 4px;
  transform: translateX(-50%);
  display: flex;
  flex-direction: column;
  align-items: center;
  line-height: 1.05;
  pointer-events: none;
}

.speed-readout strong {
  font-size: 24px;
  font-weight: 800;
  color: var(--hmi-text);
  letter-spacing: -0.02em;
}

.speed-readout strong.accent { color: var(--hmi-accent); }
.speed-readout strong.warn { color: var(--hmi-warn); }

.speed-readout .unit {
  font-size: 11px;
  font-weight: 700;
  color: var(--hmi-muted);
  margin-top: 1px;
}

/* 右：舵轮转向角盘 */
.steer-body {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  gap: 6px;
}

.steer-svg {
  width: 96px;
  height: 80px;
  flex-shrink: 0;
  display: block;
}

.steer-readout {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  gap: 3px;
}

.steer-val {
  display: flex;
  align-items: baseline;
  gap: 2px;
  line-height: 1.05;
}

.steer-val strong {
  font-size: 23px;
  font-weight: 800;
  color: var(--hmi-text);
  letter-spacing: -0.02em;
}

.steer-val.accent strong { color: var(--hmi-accent); }
.steer-val.warn strong { color: var(--hmi-warn); }
.steer-val.ok strong { color: var(--hmi-text); }
.steer-val.muted strong { color: var(--hmi-muted); }

.steer-val .unit {
  font-size: 14px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.steer-sub {
  font-size: 12px;
  font-weight: 600;
  color: var(--hmi-muted);
  white-space: nowrap;
}

/* SVG 统一精密仪表样式 */
.arc-track {
  fill: none;
  stroke: var(--hmi-surface-inset);
  stroke-width: 7.5;
  stroke-linecap: round;
}

.arc-track.thin {
  stroke-width: 5.5;
}

.arc-fill {
  fill: none;
  stroke: var(--hmi-accent);
  stroke-width: 7.5;
  stroke-linecap: round;
  transition: stroke-dashoffset 140ms ease-out, stroke 140ms ease;
}

.arc-fill.thin {
  stroke-width: 5.5;
}

.arc-fill.warn { stroke: var(--hmi-warn); }
.arc-fill.ok { stroke: var(--hmi-ok); }
.arc-fill.muted { stroke: var(--hmi-muted); }

.arc-tip {
  fill: var(--hmi-accent);
  stroke: var(--hmi-surface-2);
  stroke-width: 2;
}

.arc-tip.warn { fill: var(--hmi-warn); }
.arc-tip.muted { fill: var(--hmi-muted); }

.arc-ticks line {
  stroke: var(--hmi-muted);
  stroke-width: 1.2;
  stroke-linecap: round;
  opacity: 0.45;
}

.arc-ticks line.major {
  stroke-width: 1.8;
  opacity: 0.72;
}

.arc-ticks line.zero {
  stroke: var(--hmi-text-2);
  stroke-width: 2;
  opacity: 0.82;
}

.scale-txt {
  font-size: 9.5px;
  font-weight: 700;
  fill: var(--hmi-muted);
  font-family: 'JetBrains Mono', Consolas, monospace;
}

.scale-txt.zero-txt {
  font-size: 9px;
  fill: var(--hmi-text-2);
}

.center-axis {
  stroke: var(--hmi-line-strong);
  stroke-width: 1.2;
  stroke-dasharray: 3 3;
}

.hub-ring {
  fill: var(--hmi-surface-1);
  stroke: var(--hmi-line);
  stroke-width: 1.2;
}

.wheel-group {
  transform-origin: 52px 54px;
  transition: transform 120ms cubic-bezier(0.2, 0.8, 0.2, 1);
}

.wheel-group.dimmed {
  opacity: 0.45;
}

.tire-body {
  fill: var(--hmi-text-2);
  stroke: var(--hmi-accent);
  stroke-width: 1.8;
}

.wheel-group.dimmed .tire-body {
  stroke: var(--hmi-muted);
  stroke-dasharray: 3 2;
}

.tire-tread {
  stroke: var(--hmi-surface-2);
  stroke-width: 1.4;
  stroke-linecap: round;
  opacity: 0.65;
}

.tire-nose {
  fill: none;
  stroke: #ffffff;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.tire-axle {
  fill: var(--hmi-accent);
  stroke: var(--hmi-surface-2);
  stroke-width: 1.4;
}

@media (prefers-reduced-motion: reduce) {
  .arc-fill,
  .wheel-group {
    transition: none;
  }
}
</style>
