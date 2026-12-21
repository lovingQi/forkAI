<template>
  <section
    data-testid="hmi-running"
    class="run"
    :class="{
      isPaused: paused && !alertInfo && !showCharging,
      isAlert: Boolean(alertInfo),
      isCharge: showCharging && !alertInfo
    }"
  >
    <div class="edge-band top" aria-hidden="true"></div>

    <!-- 遇避障 / 定位丢失 / 断连：原地切换为左车体四向高亮 + 右大字指引（仍不暴露误触按钮） -->
    <div
      v-if="alertInfo"
      data-testid="hmi-running-alert"
      class="alert-stage"
      role="alert"
      aria-live="assertive"
    >
      <div class="alert-visual">
        <div class="visual-head">
          <span class="alert-chip">
            <span class="chip-dot" aria-hidden="true"></span>
            <span>{{ alertInfo.badge }}</span>
          </span>
          <span class="model-tag hmi-num">{{ modelLabel }}</span>
        </div>

        <HmiVehicleStage
          :theme="hmi.settings.theme"
          :tone="alertInfo.stageTone"
          :obstacle-dir="alertInfo.obstacleDir"
          :perimeter-tone="alertInfo.perimeterTone"
          :loc-ring-tone="alertInfo.locRingTone"
          :charging="robot.charging"
          :online="isOnline"
        />
      </div>

      <div class="alert-info">
        <div class="alert-kicker">
          <HmiIcon :name="alertInfo.icon" :size="24" />
          <span>{{ alertInfo.kicker }}</span>
          <span v-if="alertInfo.code" class="code-pill hmi-mono">{{ alertInfo.code }}</span>
        </div>

        <h1 class="alert-title">{{ alertInfo.title }}</h1>

        <div class="alert-guide">
          <HmiIcon :name="alertInfo.icon" :size="22" />
          <span>{{ alertInfo.guide }}</span>
        </div>

        <div class="mission-ctx">
          <div class="ctx-row">
            <span class="ctx-label">当前任务</span>
            <span v-if="sourceBadge" class="ext-pill">{{ sourceBadge }}</span>
            <strong class="ctx-val">{{ missionTitle }}</strong>
            <span v-if="paused" class="ctx-pill warn">已暂停</span>
          </div>
          <div class="ctx-row">
            <span class="ctx-label">受阻步骤</span>
            <strong class="ctx-val">{{ current }}</strong>
          </div>
          <p class="ctx-hint">{{ alertInfo.hint }}</p>
        </div>
      </div>
    </div>

    <!-- 已对接充电：整屏充电展示（告警优先于充电态） -->
    <div
      v-else-if="showCharging"
      data-testid="hmi-charging"
      class="charge-stage"
      role="status"
      aria-live="polite"
    >
      <div class="charge-visual">
        <div class="visual-head">
          <span class="charge-chip">
            <span class="chip-dot" aria-hidden="true"></span>
            <span>充电中</span>
          </span>
          <span class="model-tag hmi-num">{{ modelLabel }}</span>
        </div>
        <HmiVehicleStage
          :theme="hmi.settings.theme"
          :tone="'ok'"
          :obstacle-dir="null"
          :perimeter-tone="null"
          :loc-ring-tone="'ok'"
          :charging="true"
          :online="isOnline"
          :show-callout="false"
        />
      </div>

      <div class="charge-info">
        <h1>正在充电</h1>
        <p class="charge-pct hmi-num">
          <strong>{{ batteryDisplay }}</strong>
          <span class="unit">%</span>
        </p>
        <div class="cell" aria-hidden="true">
          <svg class="cell-svg" viewBox="0 0 280 88">
            <rect x="4" y="10" width="248" height="68" rx="14" fill="none" stroke="currentColor" stroke-width="5" />
            <rect x="256" y="28" width="16" height="32" rx="5" fill="currentColor" opacity="0.55" />
            <rect
              x="16"
              y="22"
              :width="cellFill"
              height="44"
              rx="8"
              class="cell-fill"
            />
          </svg>
          <HmiIcon name="bolt" :size="36" class="cell-bolt" />
        </div>
        <p class="charge-hint">已对接充电桩，请保持驻车</p>
        <button
          v-if="chargeOnly"
          type="button"
          class="home-btn"
          data-testid="hmi-charging-home"
          @click="emit('dismissCharge')"
        >
          返回首页
        </button>
      </div>
    </div>

    <!-- 正常执行 / 暂停：保持简洁远距大字视图 -->
    <div v-else class="content">
      <p class="name">
        <span class="live-dot" aria-hidden="true"></span>
        <span v-if="sourceBadge" class="ext-pill">{{ sourceBadge }}</span>
        <span>{{ missionTitle }}</span>
      </p>
      <h1>{{ current }}</h1>
      <p v-if="isExternal && currentCall" class="step-call hmi-mono">{{ currentCall }}</p>
      <p v-if="paused" class="paused">已暂停</p>
    </div>

    <div class="edge-band bottom" aria-hidden="true"></div>
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import { useTraceStore } from '@/stores/trace'
import { resolveVehicleFault, sortResolvedFaults } from '@/utils/faults'
import { OBSTACLE_META, resolveObstacleDir, type ObstacleDir } from '@/utils/truckState'
import HmiIcon, { type HmiIconName } from '@/hmi/components/HmiIcon.vue'
import HmiVehicleStage from '@/hmi/components/HmiVehicleStage.vue'

withDefaults(
  defineProps<{
    chargeOnly?: boolean
  }>(),
  { chargeOnly: false }
)
const emit = defineEmits<{ dismissCharge: [] }>()

const hmi = useHmiStore()
const robot = useRobotStore()
const session = useSessionStore()
const trace = useTraceStore()

const paused = computed(() => session.flowStatus === 'paused' || trace.mission?.status === 'paused')
const isExternal = computed(() => trace.mission?.source === 'external')
const sourceBadge = computed(() => {
  const src = trace.mission?.source
  if (src === 'external') return '外部调度'
  if (src === 'route') return '后台下发'
  return ''
})
const missionTitle = computed(() => trace.mission?.title || '任务执行中')
const modelLabel = computed(() => (robot.robotType ? robot.robotType.toUpperCase() : 'R1500'))
const activeStep = computed(() => {
  const steps = trace.mission?.steps || []
  return steps.find((s) => s.status === 'running' || s.status === 'paused') || null
})
const current = computed(() => activeStep.value?.label || trace.caption?.msg || '正在执行')
const currentCall = computed(() => activeStep.value?.call || '')

const isOnline = computed(() => robot.connected)
const batteryPct = computed(() => {
  if (robot.battery == null) return 0
  return Math.max(0, Math.min(100, Math.round(Number(robot.battery))))
})
const batteryDisplay = computed(() => (robot.battery == null ? '-' : String(batteryPct.value)))
const cellFill = computed(() => 8 + (batteryPct.value / 100) * 216)
const showCharging = computed(() => isOnline.value && robot.charging)

interface RunningAlert {
  badge: string
  kicker: string
  code?: string
  title: string
  guide: string
  hint: string
  icon: HmiIconName
  stageTone: 'danger' | 'muted'
  obstacleDir: ObstacleDir | null
  perimeterTone: 'danger' | 'warn' | null
  locRingTone: 'ok' | 'warn' | 'danger'
}

const topActiveFault = computed(() => {
  if (!isOnline.value) return null
  const list = sortResolvedFaults(robot.faults.active.map((f) => resolveVehicleFault(f, hmi.faultCatalog)))
  return list.find((f) => f.code !== 'ERROR0900') || null
})

// 急停由更高层级的 HmiEstopBanner 接管；此处处理运行中的离线、定位丢失、四向避障、车端活跃错误码与其它告警
const alertInfo = computed<RunningAlert | null>(() => {
  if (!isOnline.value) {
    return {
      badge: '车端离线',
      kicker: '通信中断',
      title: '车端离线',
      guide: '车端通信断开，请检查电源与网络',
      hint: '通信恢复后将自动同步任务状态',
      icon: 'alert',
      stageTone: 'muted',
      obstacleDir: null,
      perimeterTone: null,
      locRingTone: 'ok'
    }
  }
  if (robot.alarm === 'estop') return null
  if (robot.alarm === 'lost') {
    const locFault = topActiveFault.value?.code === 'ERROR0508' || topActiveFault.value?.code === 'ERROR0603'
      ? topActiveFault.value
      : null
    return {
      badge: '定位告警',
      kicker: '导航中断',
      code: locFault?.code || 'ERROR0508',
      title: '定位丢失',
      guide: locFault?.suggestion || '定位已丢失，请在后台地图重定位',
      hint: '完成重定位后可通过语音或后台继续任务',
      icon: 'radar',
      stageTone: 'danger',
      obstacleDir: null,
      perimeterTone: null,
      locRingTone: 'danger'
    }
  }
  const dir = resolveObstacleDir(robot.alarm, robot.truckState)
  if (dir) {
    const meta = OBSTACLE_META[dir]
    return {
      badge: meta.label,
      kicker: '安全避障触发',
      code: robot.faults.active.some((f) => f.code === 'ERROR0900') ? 'ERROR0900' : undefined,
      title: meta.label,
      guide: meta.guide,
      hint: '请移开障碍物，通道畅通后将自动恢复行驶',
      icon: 'alert',
      stageTone: 'danger',
      obstacleDir: dir,
      perimeterTone: dir === 'generic' ? 'danger' : null,
      locRingTone: 'ok'
    }
  }
  if (topActiveFault.value) {
    const f = topActiveFault.value
    return {
      badge: f.code,
      kicker: `车端故障 · ${f.category}`,
      code: f.code,
      title: f.title,
      guide: f.suggestion,
      hint: f.detail && f.detail !== f.title ? `车端详情：${f.detail}` : '故障消除后自动恢复执行界面',
      icon: 'alert',
      stageTone: 'danger',
      obstacleDir: null,
      perimeterTone: 'danger',
      locRingTone: 'ok'
    }
  }
  if (robot.alarm && robot.alarm !== 'normal') {
    return {
      badge: `告警 · ${robot.alarm}`,
      kicker: '系统告警',
      title: `告警 · ${robot.alarm}`,
      guide: '车辆上报异常告警，请检查车体状态',
      hint: '告警消除后自动恢复执行界面',
      icon: 'alert',
      stageTone: 'danger',
      obstacleDir: null,
      perimeterTone: 'danger',
      locRingTone: 'ok'
    }
  }
  return null
})
</script>

<style scoped>
.run {
  position: fixed;
  inset: 0;
  z-index: 55;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 44px 56px;
  background-color: var(--hmi-canvas);
  background-image: radial-gradient(760px 440px at 50% 50%, var(--hmi-accent-soft), transparent 74%);
  color: var(--hmi-text);
  text-align: center;
  overflow: hidden;
  box-sizing: border-box;
}

.run.isPaused {
  background-image: radial-gradient(760px 440px at 50% 50%, var(--hmi-warn-soft), transparent 74%);
}

.run.isAlert {
  background-image: radial-gradient(880px 520px at 32% 50%, var(--hmi-danger-soft), transparent 74%);
  text-align: left;
}

.run.isCharge {
  background-image: radial-gradient(880px 540px at 32% 48%, var(--hmi-ok-soft), transparent 74%);
  text-align: left;
}

.edge-band {
  position: absolute;
  left: 0;
  right: 0;
  height: 6px;
  background: linear-gradient(
    90deg,
    transparent 0%,
    var(--hmi-accent) 30%,
    var(--hmi-accent-2) 50%,
    var(--hmi-accent) 70%,
    transparent 100%
  );
  background-size: 200% 100%;
  animation: run-sweep 2.8s linear infinite;
}

.edge-band.top {
  top: 0;
  box-shadow: 0 2px 18px var(--hmi-accent-glow);
}
.edge-band.bottom {
  bottom: 0;
  animation-direction: reverse;
  box-shadow: 0 -2px 18px var(--hmi-accent-glow);
}

.run.isPaused .edge-band {
  background: linear-gradient(90deg, transparent 0%, var(--hmi-warn) 50%, transparent 100%);
  box-shadow: none;
  animation: pause-breathe 2.2s ease-in-out infinite;
}

.run.isAlert .edge-band {
  height: 8px;
  background: linear-gradient(90deg, transparent 0%, var(--hmi-danger) 28%, #ef4444 50%, var(--hmi-danger) 72%, transparent 100%);
  box-shadow: 0 0 22px rgba(220, 38, 38, 0.45);
  animation: pause-breathe 1.2s ease-in-out infinite;
}

.run.isCharge .edge-band {
  background: linear-gradient(
    90deg,
    transparent 0%,
    var(--hmi-ok) 28%,
    #34d399 50%,
    var(--hmi-ok) 72%,
    transparent 100%
  );
  box-shadow: 0 2px 18px rgba(5, 150, 105, 0.35);
}

@keyframes run-sweep {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

@keyframes pause-breathe {
  0%, 100% { opacity: 0.42; }
  50% { opacity: 1; }
}

/* 正常简洁大字布局 */
.content {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 32px;
  max-width: 1120px;
}

.name {
  margin: 0;
  padding: 12px 28px;
  border-radius: 999px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line-strong);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  font-size: 26px;
  font-weight: 700;
  color: var(--hmi-text-2);
  display: inline-flex;
  align-items: center;
  gap: 12px;
}

.live-dot {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: var(--hmi-accent);
  box-shadow: 0 0 12px var(--hmi-accent-glow);
  animation: dot-glow 1.8s ease-in-out infinite;
}

.run.isPaused .live-dot {
  background: var(--hmi-warn);
  box-shadow: none;
  animation: none;
}

@keyframes dot-glow {
  0%, 100% { transform: scale(0.9); opacity: 0.7; }
  50% { transform: scale(1.15); opacity: 1; }
}

h1 {
  margin: 0;
  font-size: clamp(68px, 7.6vw, 108px);
  font-weight: 800;
  line-height: 1.14;
  letter-spacing: -0.02em;
  text-wrap: balance;
}

.paused {
  margin: 0;
  padding: 10px 30px;
  border-radius: 999px;
  background: var(--hmi-warn-soft);
  border: 1px solid var(--hmi-warn);
  font-size: 26px;
  font-weight: 800;
  color: var(--hmi-warn);
  letter-spacing: 0.08em;
}

.ext-pill {
  padding: 4px 12px;
  border-radius: 999px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent);
  color: var(--hmi-accent);
  font-size: 16px;
  font-weight: 800;
  flex-shrink: 0;
}

.step-call {
  margin: -14px 0 0;
  font-size: 22px;
  font-weight: 600;
  color: var(--hmi-muted);
  letter-spacing: 0.02em;
}

/* 遇障 / 定位丢失双栏警示布局 */
.alert-stage {
  position: relative;
  z-index: 1;
  width: 100%;
  max-width: 1168px;
  height: 100%;
  max-height: 676px;
  display: grid;
  grid-template-columns: 512px 1fr;
  gap: 44px;
  align-items: center;
}

.alert-visual {
  height: 100%;
  max-height: 610px;
  border-radius: 30px;
  background: var(--hmi-surface-1);
  border: 1.5px solid var(--hmi-danger);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow-lg);
  padding: 20px 28px 18px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  overflow: hidden;
  box-sizing: border-box;
  position: relative;
}

.alert-visual :deep(.vehicle-box) {
  max-width: 78%;
  height: 86%;
}

.alert-visual::before {
  content: '';
  position: absolute;
  inset: 0;
  background: radial-gradient(360px 280px at 50% 48%, var(--hmi-danger-soft), transparent 74%);
  pointer-events: none;
}

.visual-head {
  position: relative;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.alert-chip {
  height: 36px;
  padding: 0 14px;
  border-radius: 999px;
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
  font-size: 16px;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.chip-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: currentColor;
}

.model-tag {
  font-size: 14px;
  font-weight: 700;
  letter-spacing: 0.1em;
  color: var(--hmi-muted);
  padding: 5px 12px;
  border-radius: 10px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
}

.alert-info {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 22px;
  min-width: 0;
}

.alert-kicker {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  padding: 10px 20px;
  border-radius: 999px;
  background: var(--hmi-danger-soft);
  border: 1px solid var(--hmi-danger);
  color: var(--hmi-danger);
  font-size: 20px;
  font-weight: 800;
  letter-spacing: 0.04em;
}

.code-pill {
  padding: 2px 10px;
  border-radius: 8px;
  background: var(--hmi-danger);
  color: #ffffff;
  font-size: 16px;
  font-weight: 800;
  letter-spacing: 0.04em;
}

.alert-title {
  margin: 0;
  font-size: clamp(58px, 5.8vw, 84px);
  font-weight: 800;
  line-height: 1.08;
  letter-spacing: -0.02em;
  color: var(--hmi-text);
}

.alert-guide {
  width: 100%;
  box-sizing: border-box;
  padding: 18px 22px;
  border-radius: 18px;
  background: var(--hmi-danger-soft);
  border: 1.5px solid var(--hmi-danger);
  color: var(--hmi-danger);
  font-size: 24px;
  font-weight: 700;
  line-height: 1.35;
  display: flex;
  align-items: center;
  gap: 12px;
}

.mission-ctx {
  width: 100%;
  box-sizing: border-box;
  padding: 20px 24px;
  border-radius: 22px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.ctx-row {
  display: flex;
  align-items: center;
  gap: 14px;
  font-size: 20px;
}

.ctx-label {
  flex-shrink: 0;
  color: var(--hmi-muted);
  font-weight: 600;
}

.ctx-val {
  color: var(--hmi-text);
  font-weight: 700;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ctx-pill.warn {
  margin-left: auto;
  padding: 4px 12px;
  border-radius: 999px;
  background: var(--hmi-warn-soft);
  color: var(--hmi-warn);
  font-size: 15px;
  font-weight: 800;
}

.ctx-hint {
  margin: 4px 0 0;
  padding-top: 12px;
  border-top: 1px solid var(--hmi-line);
  font-size: 17px;
  color: var(--hmi-text-2);
}

.charge-stage {
  position: relative;
  z-index: 1;
  width: 100%;
  max-width: 1168px;
  height: 100%;
  max-height: 676px;
  display: grid;
  grid-template-columns: 512px 1fr;
  gap: 44px;
  align-items: center;
}

.charge-visual {
  height: 100%;
  max-height: 610px;
  border-radius: 30px;
  background: var(--hmi-surface-1);
  border: 1.5px solid var(--hmi-ok);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow-lg);
  padding: 20px 28px 18px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  overflow: hidden;
  box-sizing: border-box;
  position: relative;
}

.charge-visual :deep(.vehicle-box) {
  max-width: 78%;
  height: 86%;
}

.charge-visual::before {
  content: '';
  position: absolute;
  inset: 0;
  background: radial-gradient(360px 280px at 50% 48%, var(--hmi-ok-soft), transparent 74%);
  pointer-events: none;
}

.charge-chip {
  height: 36px;
  padding: 0 14px;
  border-radius: 999px;
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
  font-size: 16px;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.charge-chip .chip-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: currentColor;
  box-shadow: 0 0 10px currentColor;
  animation: dot-glow 1.8s ease-in-out infinite;
}

.charge-info {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 18px;
  min-width: 0;
}

.charge-info h1 {
  font-size: clamp(64px, 6.4vw, 96px);
}

.charge-pct {
  margin: 0;
  display: flex;
  align-items: baseline;
  gap: 8px;
  color: var(--hmi-ok);
  line-height: 1;
}

.charge-pct strong {
  font-size: clamp(72px, 7.2vw, 108px);
  font-weight: 800;
  letter-spacing: -0.03em;
  font-variant-numeric: tabular-nums;
}

.charge-pct .unit {
  font-size: 32px;
  font-weight: 700;
  opacity: 0.78;
}

.cell {
  position: relative;
  width: min(100%, 420px);
  color: var(--hmi-ok);
}

.cell-svg {
  width: 100%;
  height: auto;
  display: block;
  overflow: visible;
}

.cell-fill {
  fill: var(--hmi-ok);
  animation: cell-pulse 2.4s ease-in-out infinite;
}

.cell-bolt {
  position: absolute;
  right: 36px;
  top: 50%;
  transform: translateY(-50%);
  color: var(--hmi-accent-text);
  filter: drop-shadow(0 1px 2px rgba(15, 29, 54, 0.28));
}

.charge-hint {
  margin: 0;
  font-size: 24px;
  font-weight: 700;
  color: var(--hmi-text-2);
}

.home-btn {
  margin-top: 8px;
  min-height: 64px;
  padding: 0 36px;
  border: 1.5px solid var(--hmi-line-strong);
  border-radius: 18px;
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 24px;
  font-weight: 800;
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  cursor: pointer;
}

.home-btn:focus-visible {
  outline: 3px solid var(--hmi-ok);
  outline-offset: 3px;
}

@keyframes cell-pulse {
  0%, 100% { opacity: 0.78; }
  50% { opacity: 1; }
}

@media (prefers-reduced-motion: reduce) {
  .edge-band,
  .live-dot,
  .charge-chip .chip-dot,
  .cell-fill {
    animation: none;
  }
}
</style>
