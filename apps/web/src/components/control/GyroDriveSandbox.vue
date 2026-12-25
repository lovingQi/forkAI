<template>
  <section class="gyro-sandbox" data-testid="gyro-sandbox">
    <div class="sandbox-banner" role="status">
      <span class="badge">沙盒预览</span>
      <span>仅测试体感手感，<strong>不会发送任何控车指令</strong></span>
    </div>

    <div class="sensor-bar">
      <div class="sensor-meta">
        <span class="dot" :class="statusDotClass" />
        <span class="sensor-label">{{ statusText }}</span>
        <span v-if="sensorState === 'active' && !simulateDrag" class="hz-pill">{{ sampleHz }} Hz</span>
      </div>
      <div class="sensor-actions">
        <button
          v-if="!simulateDrag && sensorState !== 'active'"
          type="button"
          class="mini-btn primary"
          :disabled="sensorState === 'requesting'"
          @click="enableSensor"
        >
          {{ sensorState === 'requesting' ? '授权中...' : '启用陀螺仪' }}
        </button>
        <button
          type="button"
          class="mini-btn"
          :class="{ active: simulateDrag }"
          @click="toggleSimulateDrag"
        >
          {{ simulateDrag ? '退出拖拽模拟' : '拖拽模拟' }}
        </button>
      </div>
    </div>

    <p v-if="!simulateDrag && sensorState !== 'active'" class="sensor-hint">
      {{ sensorHint }}
      <template v-if="sensorState === 'insecure' && httpsHintUrl">
        <br />
        建议打开：<code class="url-code">{{ httpsHintUrl }}</code>
      </template>
    </p>

    <p v-if="!simulateDrag && sensorState === 'active' && nearGimbalLock" class="gimbal-warn">
      当前手机接近完全竖直，请稍微放平至 20°~65° 握持角度再按住使能。
    </p>

    <!-- 姿态向量雷达 + 叉车轨迹预览 -->
    <div
      ref="radarRef"
      class="radar-wrap"
      :class="{ engaged, fault: faultLatched, draggable: simulateDrag }"
      @pointerdown="onRadarDown"
      @pointermove="onRadarMove"
      @pointerup="onRadarUp"
      @pointercancel="onRadarUp"
    >
      <svg class="radar-svg" viewBox="-120 -120 240 240" aria-label="手机姿态与叉车运动向量预览">
        <!-- 外圈满速环与辅助刻度 -->
        <circle cx="0" cy="0" r="100" class="ring-outer" />
        <circle cx="0" cy="0" r="55" class="ring-mid" />
        <circle cx="0" cy="0" :r="deadzoneRadius" class="ring-deadzone" />
        <line x1="-104" y1="0" x2="104" y2="0" class="axis-line" />
        <line x1="0" y1="-104" x2="0" y2="104" class="axis-line" />

        <!-- 方向文字 -->
        <text x="0" y="-107" text-anchor="middle" class="axis-text">前倾 · 前进</text>
        <text x="0" y="116" text-anchor="middle" class="axis-text">后仰 · 后退</text>
        <text x="-106" y="4" text-anchor="end" class="axis-text">左转</text>
        <text x="106" y="4" text-anchor="start" class="axis-text">右转</text>

        <!-- 预测行驶轨迹弧线 -->
        <path v-if="engaged && !sample.inDeadzone" :d="trajectoryPath" class="traj-path" />

        <!-- 中心迷你叉车剪影（随转向微微偏转） -->
        <g :transform="`rotate(${forkliftPreviewAngle})`">
          <rect x="-12" y="-15" width="24" height="30" rx="4" class="forklift-body" />
          <rect x="-8" y="-27" width="3.5" height="12" rx="1" class="forklift-tine" />
          <rect x="4.5" y="-27" width="3.5" height="12" rx="1" class="forklift-tine" />
        </g>

        <!-- 倾角向量与光球 -->
        <line v-if="engaged" x1="0" y1="0" :x2="reticleX" :y2="reticleY" class="vector-line" />
        <circle
          :cx="reticleX"
          :cy="reticleY"
          :r="engaged ? 10 : 7"
          class="reticle-dot"
          :class="{ active: engaged && !sample.inDeadzone, idle: !engaged }"
        />
      </svg>

      <div class="radar-overlay-top">
        <span class="intent-chip" :class="{ active: engaged && !sample.inDeadzone, fault: faultLatched }">
          {{ sample.intentLabel }}
        </span>
        <span v-if="simulateDrag" class="drag-tip">直接在圆盘上按住拖拽</span>
      </div>
    </div>

    <!-- 模拟控车输出遥测 -->
    <div class="telemetry-grid">
      <div class="metric">
        <span class="k">模拟线速 trans</span>
        <strong class="v" :class="{ active: sample.trans !== 0 }">{{ sample.trans }} <small>mm/s</small></strong>
      </div>
      <div class="metric">
        <span class="k">模拟转向 rot</span>
        <strong class="v" :class="{ active: sample.rot !== 0 }">{{ sample.rot }}</strong>
      </div>
      <div class="metric">
        <span class="k">相对倾角 Δ俯仰/Δ横滚</span>
        <strong class="v">{{ fmtDeg(sample.deltaPitchDeg) }} / {{ fmtDeg(sample.deltaRollDeg) }}</strong>
      </div>
    </div>

    <!-- 大拇指死人开关（Hold-to-Enable） -->
    <button
      v-if="!simulateDrag"
      type="button"
      class="deadman-btn"
      data-testid="gyro-deadman-btn"
      :class="{ engaged, fault: faultLatched }"
      :disabled="!canEngage"
      @pointerdown.prevent="onDeadmanDown"
      @pointerup="onDeadmanUp"
      @pointercancel="onDeadmanUp"
      @lostpointercapture="onDeadmanUp"
    >
      <span class="deadman-title">
        {{ engaged ? '体感已激活 · 松手立即停' : canEngage ? '按住启动体感（自动标定零点）' : '请先启用陀螺仪' }}
      </span>
      <span class="deadman-sub">
        <template v-if="engaged">
          模拟 10Hz 帧 #{{ simFrameCount }} · 看门狗 {{ watchdogRemainMs }}ms
        </template>
        <template v-else>
          {{ lastStopReason }}
        </template>
      </span>
    </button>
    <p v-else class="stop-note">{{ lastStopReason }}</p>

    <!-- 可折叠手感调参区 -->
    <details class="tuning-box">
      <summary>手感调参与原始传感器诊断</summary>
      <div class="tuning-grid">
        <label class="tune-row">
          <span>死区角度</span>
          <el-slider v-model="tuning.deadzoneDeg" :min="3" :max="15" :step="1" />
          <span class="val">{{ tuning.deadzoneDeg }}°</span>
        </label>
        <label class="tune-row">
          <span>满速倾角</span>
          <el-slider v-model="tuning.maxTiltDeg" :min="18" :max="45" :step="1" />
          <span class="val">{{ tuning.maxTiltDeg }}°</span>
        </label>
        <label class="tune-row">
          <span>模拟限速</span>
          <el-slider v-model="tuning.maxTrans" :min="100" :max="500" :step="50" />
          <span class="val">{{ tuning.maxTrans }}</span>
        </label>
        <label class="tune-row">
          <span>转向幅度</span>
          <el-slider v-model="tuning.maxRot" :min="20" :max="80" :step="5" />
          <span class="val">{{ tuning.maxRot }}</span>
        </label>
        <div class="tune-switches">
          <div class="sw-item">
            <span>响应曲线</span>
            <div class="seg">
              <button
                type="button"
                class="seg-btn"
                :class="{ on: tuning.curve === 'quadratic' }"
                @click="tuning.curve = 'quadratic'"
              >
                二次方（细腻）
              </button>
              <button
                type="button"
                class="seg-btn"
                :class="{ on: tuning.curve === 'linear' }"
                @click="tuning.curve = 'linear'"
              >
                线性
              </button>
            </div>
          </div>
          <div class="sw-item">
            <span>姿态突变/防摔保护</span>
            <el-switch v-model="shockGuardEnabled" />
          </div>
          <div class="sw-item">
            <span>后退转向反向（对齐车端）</span>
            <el-switch v-model="tuning.invertSteerOnReverse" />
          </div>
        </div>
        <div class="raw-diag">
          <span>raw β: {{ fmtNullable(rawBeta) }}</span>
          <span>raw γ: {{ fmtNullable(rawGamma) }}</span>
          <span>screen: {{ screenAngle }}°</span>
          <span>HTTPS: {{ isSecure ? '是' : '否' }}</span>
        </div>
      </div>
    </details>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { clamp } from '@/composables/gyroDriveMath'
import { useGyroSandbox } from '@/composables/useGyroSandbox'

const props = defineProps<{ maxTrans?: number }>()

const {
  isSecure,
  sensorState,
  sensorHint,
  tuning,
  shockGuardEnabled,
  simulateDrag,
  rawBeta,
  rawGamma,
  screenAngle,
  nearGimbalLock,
  engaged,
  lastStopReason,
  faultLatched,
  sampleHz,
  simFrameCount,
  watchdogRemainMs,
  sample,
  canEngage,
  enableSensor,
  engage,
  disengage,
  setVirtualTilt
} = useGyroSandbox(props.maxTrans)

watch(
  () => props.maxTrans,
  (val) => {
    if (typeof val === 'number' && Number.isFinite(val)) {
      tuning.maxTrans = clamp(val, 100, 500)
    }
  }
)

const radarRef = ref<HTMLElement | null>(null)
let activeDeadmanPointer: number | null = null
let activeDragPointer: number | null = null

const httpsHintUrl = computed(() => {
  if (typeof window === 'undefined') return ''
  const host = window.location.hostname
  if (!host) return ''
  return `https://${host}:19443/${window.location.hash || '#/control'}`
})

const statusText = computed(() => {
  if (simulateDrag.value) return '模拟拖拽模式'
  const map: Record<string, string> = {
    idle: '传感器未启用',
    requesting: '等待权限确认',
    active: '陀螺仪在线',
    denied: '权限被拒绝',
    insecure: '需 HTTPS 安全环境',
    unsupported: '浏览器不支持',
    'no-data': '未检测到陀螺仪'
  }
  return map[sensorState.value] || sensorState.value
})

const statusDotClass = computed(() => {
  if (simulateDrag.value) return 'sim'
  if (sensorState.value === 'active') return 'ok'
  if (sensorState.value === 'denied' || sensorState.value === 'insecure' || sensorState.value === 'unsupported') {
    return 'err'
  }
  return 'warn'
})

const deadzoneRadius = computed(() => {
  const ratio = clamp(tuning.deadzoneDeg / Math.max(10, tuning.maxTiltDeg), 0.12, 0.7)
  return Math.round(ratio * 100)
})

const reticleX = computed(() => {
  if (!engaged.value) return 0
  return Math.round(clamp(sample.value.deltaRollDeg / Math.max(10, tuning.maxTiltDeg), -1, 1) * 96)
})

const reticleY = computed(() => {
  if (!engaged.value) return 0
  // SVG Y 轴向下为正，前倾 (deltaPitch > 0) 应向上移动
  return Math.round(clamp(-sample.value.deltaPitchDeg / Math.max(10, tuning.maxTiltDeg), -1, 1) * 96)
})

const forkliftPreviewAngle = computed(() => {
  if (!engaged.value || sample.value.inDeadzone) return 0
  return Math.round(sample.value.normRight * 28)
})

const trajectoryPath = computed(() => {
  const fwd = sample.value.normForward
  const right = sample.value.normRight
  if (Math.abs(fwd) < 0.01 && Math.abs(right) > 0.01) {
    // 原地旋转：画弧形提示
    const dir = right > 0 ? 1 : -1
    return `M ${-dir * 26} -22 A 34 34 0 0 ${dir > 0 ? 1 : 0} ${dir * 26} -22`
  }
  const len = fwd * 78
  const endY = -len
  const bendX = right * Math.abs(len) * 0.72
  return `M 0 0 Q 0 ${Math.round(endY * 0.55)} ${Math.round(bendX)} ${Math.round(endY)}`
})

function fmtDeg(v: number) {
  const sign = v > 0.05 ? '+' : ''
  return `${sign}${v.toFixed(1)}°`
}

function fmtNullable(v: number | null) {
  return v === null ? '--' : `${v.toFixed(1)}°`
}

function toggleSimulateDrag() {
  disengage('切换模式归零')
  simulateDrag.value = !simulateDrag.value
}

function onDeadmanDown(ev: PointerEvent) {
  if (!canEngage.value || simulateDrag.value) return
  const el = ev.currentTarget as HTMLElement
  el.setPointerCapture?.(ev.pointerId)
  activeDeadmanPointer = ev.pointerId
  engage()
}

function onDeadmanUp(ev: PointerEvent) {
  if (activeDeadmanPointer !== null && ev.pointerId !== activeDeadmanPointer) return
  activeDeadmanPointer = null
  disengage('松手归零')
}

function updateDragFromEvent(ev: PointerEvent) {
  const box = radarRef.value?.getBoundingClientRect()
  if (!box || box.width <= 0 || box.height <= 0) return
  const cx = box.left + box.width / 2
  const cy = box.top + box.height / 2
  const radius = Math.min(box.width, box.height) * 0.42
  const nx = clamp((ev.clientX - cx) / radius, -1, 1)
  const ny = clamp((cy - ev.clientY) / radius, -1, 1)
  setVirtualTilt(ny * tuning.maxTiltDeg, nx * tuning.maxTiltDeg)
}

function onRadarDown(ev: PointerEvent) {
  if (!simulateDrag.value) return
  ev.preventDefault()
  const el = ev.currentTarget as HTMLElement
  el.setPointerCapture?.(ev.pointerId)
  activeDragPointer = ev.pointerId
  engage()
  updateDragFromEvent(ev)
}

function onRadarMove(ev: PointerEvent) {
  if (!simulateDrag.value || activeDragPointer !== ev.pointerId || !engaged.value) return
  updateDragFromEvent(ev)
}

function onRadarUp(ev: PointerEvent) {
  if (!simulateDrag.value || activeDragPointer !== ev.pointerId) return
  activeDragPointer = null
  disengage('拖拽松手归零')
}
</script>

<style scoped>
.gyro-sandbox {
  display: flex;
  flex-direction: column;
  gap: 10px;
  border: 1px solid var(--hud-line, rgba(182, 255, 59, 0.22));
  background: rgba(10, 16, 12, 0.9);
  padding: 10px;
}
.sandbox-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  font-size: 12px;
  background: rgba(245, 158, 11, 0.12);
  border: 1px solid rgba(245, 158, 11, 0.45);
  color: #fde68a;
}
.sandbox-banner .badge {
  flex: none;
  padding: 1px 6px;
  font-weight: 700;
  background: rgba(245, 158, 11, 0.28);
  color: #fef3c7;
  border-radius: 3px;
}
.sensor-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
}
.sensor-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--hud-text, #e8f5e1);
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.dot.ok { background: #4ade80; box-shadow: 0 0 8px #4ade80; }
.dot.sim { background: #38bdf8; box-shadow: 0 0 8px #38bdf8; }
.dot.warn { background: #fbbf24; }
.dot.err { background: #f87171; }
.hz-pill {
  font-family: var(--hud-mono, Consolas, monospace);
  font-size: 11px;
  color: var(--hud-accent, #b6ff3b);
  border: 1px solid rgba(182, 255, 59, 0.35);
  padding: 0 5px;
  border-radius: 3px;
}
.sensor-actions {
  display: flex;
  gap: 6px;
}
.mini-btn {
  padding: 4px 10px;
  font-size: 12px;
  border-radius: 4px;
  border: 1px solid var(--hud-line, rgba(182, 255, 59, 0.3));
  background: #101712;
  color: var(--hud-text, #e8f5e1);
  cursor: pointer;
}
.mini-btn.primary {
  border-color: var(--hud-accent, #b6ff3b);
  color: #071006;
  background: var(--hud-accent, #b6ff3b);
  font-weight: 700;
}
.mini-btn.active {
  border-color: #38bdf8;
  color: #38bdf8;
}
.sensor-hint,
.gimbal-warn,
.stop-note {
  margin: 0;
  font-size: 12px;
  line-height: 1.45;
  color: var(--hud-muted, #94a3b8);
}
.gimbal-warn {
  color: #fbbf24;
}
.url-code {
  color: var(--hud-accent, #b6ff3b);
  word-break: break-all;
}
.radar-wrap {
  position: relative;
  display: grid;
  place-items: center;
  border: 1px solid var(--hud-line, rgba(182, 255, 59, 0.2));
  background: radial-gradient(circle at center, rgba(182, 255, 59, 0.08) 0%, #070d09 72%);
  padding: 8px;
  touch-action: pan-y;
  user-select: none;
  -webkit-user-select: none;
}
.radar-wrap.engaged {
  border-color: var(--hud-accent, #b6ff3b);
}
.radar-wrap.fault {
  border-color: var(--hud-danger, #ff4d4f);
}
.radar-wrap.draggable {
  cursor: crosshair;
  touch-action: none;
}
.radar-svg {
  width: min(230px, 100%);
  height: auto;
  display: block;
}
@media (max-width: 767px) {
  .radar-svg {
    width: min(184px, 100%);
  }
}
.ring-outer { fill: none; stroke: rgba(182, 255, 59, 0.35); stroke-width: 1.2; }
.ring-mid { fill: none; stroke: rgba(182, 255, 59, 0.16); stroke-dasharray: 4 4; stroke-width: 1; }
.ring-deadzone { fill: rgba(148, 163, 184, 0.08); stroke: rgba(251, 191, 36, 0.55); stroke-dasharray: 3 3; stroke-width: 1.2; }
.axis-line { stroke: rgba(182, 255, 59, 0.16); stroke-width: 1; }
.axis-text { fill: #8fa395; font-size: 10px; }
.forklift-body { fill: rgba(182, 255, 59, 0.14); stroke: rgba(182, 255, 59, 0.7); stroke-width: 1.3; }
.forklift-tine { fill: var(--hud-accent, #b6ff3b); }
.traj-path { fill: none; stroke: #38bdf8; stroke-width: 2.5; stroke-linecap: round; stroke-dasharray: 5 4; }
.vector-line { stroke: var(--hud-accent, #b6ff3b); stroke-width: 2; stroke-linecap: round; }
.reticle-dot { fill: #fbbf24; stroke: #070d09; stroke-width: 2; transition: r 80ms ease; }
.reticle-dot.active { fill: var(--hud-accent, #b6ff3b); }
.reticle-dot.idle { fill: #64748b; }
.radar-overlay-top {
  position: absolute;
  top: 6px;
  left: 8px;
  right: 8px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  pointer-events: none;
}
.intent-chip {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 3px;
  background: rgba(15, 23, 18, 0.85);
  border: 1px solid rgba(148, 163, 184, 0.35);
  color: #cbd5e1;
}
.intent-chip.active {
  border-color: var(--hud-accent, #b6ff3b);
  color: var(--hud-accent, #b6ff3b);
}
.intent-chip.fault {
  border-color: var(--hud-danger, #ff4d4f);
  color: #fca5a5;
}
.drag-tip {
  font-size: 11px;
  color: #38bdf8;
}
.telemetry-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}
.metric {
  padding: 6px 8px;
  border: 1px solid rgba(182, 255, 59, 0.16);
  background: #0c130e;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.metric .k {
  font-size: 11px;
  color: var(--hud-muted, #7f8f84);
}
.metric .v {
  font-family: var(--hud-mono, Consolas, monospace);
  font-size: 13px;
  color: var(--hud-text, #e8f5e1);
}
.metric .v.active {
  color: var(--hud-accent, #b6ff3b);
}
.metric small {
  font-size: 10px;
  font-weight: 400;
}
.deadman-btn {
  min-height: 88px;
  border: 2px solid var(--hud-line-strong, rgba(182, 255, 59, 0.45));
  background: linear-gradient(180deg, #132016 0%, #0b140d 100%);
  color: var(--hud-text, #e8f5e1);
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 5px;
  padding: 10px;
  cursor: pointer;
  touch-action: none;
  user-select: none;
  -webkit-user-select: none;
  -webkit-touch-callout: none;
}
@media (max-width: 767px) {
  .deadman-btn {
    min-height: 72px;
    padding: 8px;
  }
}
.deadman-btn.engaged {
  border-color: var(--hud-accent, #b6ff3b);
  background: linear-gradient(180deg, rgba(182, 255, 59, 0.25) 0%, rgba(182, 255, 59, 0.1) 100%);
  color: var(--hud-accent, #b6ff3b);
  box-shadow: 0 0 18px rgba(182, 255, 59, 0.2);
}
.deadman-btn.fault {
  border-color: var(--hud-danger, #ff4d4f);
}
.deadman-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.deadman-title {
  font-size: 15px;
  font-weight: 700;
}
.deadman-sub {
  font-size: 11px;
  color: var(--hud-muted, #94a3b8);
}
.deadman-btn.engaged .deadman-sub {
  color: #d9f99d;
}
.tuning-box {
  border-top: 1px solid rgba(182, 255, 59, 0.16);
  padding-top: 8px;
  font-size: 12px;
}
.tuning-box summary {
  cursor: pointer;
  color: var(--hud-muted, #94a3b8);
  user-select: none;
}
.tuning-grid {
  margin-top: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tune-row {
  display: grid;
  grid-template-columns: 64px 1fr 40px;
  gap: 8px;
  align-items: center;
}
.tune-row .val {
  text-align: right;
  font-family: var(--hud-mono, Consolas, monospace);
  color: var(--hud-accent, #b6ff3b);
}
.tune-switches {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.sw-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.seg {
  display: inline-flex;
  border: 1px solid var(--hud-line, rgba(182, 255, 59, 0.3));
  border-radius: 4px;
  overflow: hidden;
}
.seg-btn {
  padding: 3px 8px;
  font-size: 11px;
  border: 0;
  background: #101712;
  color: var(--hud-muted, #94a3b8);
  cursor: pointer;
}
.seg-btn.on {
  background: var(--hud-accent, #b6ff3b);
  color: #071006;
  font-weight: 700;
}
.raw-diag {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-family: var(--hud-mono, Consolas, monospace);
  font-size: 11px;
  color: var(--hud-muted, #7f8f84);
  padding-top: 4px;
}
</style>
