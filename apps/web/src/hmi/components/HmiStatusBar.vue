<template>
  <header data-testid="hmi-status-bar" class="bar">
    <div class="left">
      <button v-if="showBack" class="back-btn" type="button" @click="goBack">
        <HmiIcon name="back" :size="20" />
        <span class="back-label">{{ title }}</span>
      </button>
      <div v-else class="brand">
        <span class="brand-emblem" aria-hidden="true">
          <span class="emblem-core"></span>
          <span class="emblem-dot"></span>
        </span>
        <div class="brand-text">
          <span class="brand-name">EASYFORK</span>
          <span class="brand-veh hmi-num">{{ vehicleLabel }}</span>
        </div>
      </div>
    </div>

    <div class="meta">
      <button
        v-if="faultCount > 0"
        type="button"
        data-testid="hmi-statusbar-faults"
        class="fault-pill"
        :class="hasSevereFault ? 'danger' : 'warn'"
        @click="hmi.faultDrawerOpen = true"
      >
        <HmiIcon name="alert" :size="17" />
        <span class="hmi-num">故障 {{ faultCount }}</span>
      </button>

      <span
        v-if="showBack && robot.isManualMode"
        data-testid="hmi-statusbar-manual"
        class="pill warn manual-pill"
        role="status"
      >
        <HmiIcon name="manual" :size="16" />
        <span>手动模式</span>
      </span>

      <span class="pill" :class="connTone">
        <span class="status-dot" :class="{ pulse: robot.connected || robot.directOnline }"></span>
        <span>{{ connText }}</span>
      </span>

      <button
        type="button"
        data-testid="hmi-statusbar-loc"
        class="pill loc-btn"
        :class="locTone"
        :title="locSummary.showDetail ? `${locSummary.stageLabel}：${locSummary.reason}` : locSummary.shortLabel"
        @click="hmi.openAutoLocalize(false)"
      >
        <HmiIcon name="radar" :size="16" />
        <span>{{ locText }}</span>
      </button>

      <span class="pill hmi-num" :class="batteryTone">
        <svg class="bat-svg" viewBox="0 0 26 14" aria-hidden="true">
          <rect x="1" y="1.5" width="20" height="11" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.6" />
          <rect x="22" y="4.5" width="2.5" height="5" rx="1" fill="currentColor" opacity="0.7" />
          <rect x="3.2" y="3.7" :width="batteryFill" height="6.6" rx="1.2" fill="currentColor" />
        </svg>
        <HmiIcon v-if="robot.charging" name="bolt" :size="14" class="charge-bolt" />
        <span>{{ batteryText }}</span>
      </span>

      <span class="pill" :class="holderTone">
        <HmiIcon name="control" :size="16" />
        <span>{{ holder }}</span>
      </span>

      <button class="mic-btn" type="button" @click="hmi.voiceOpen = true">
        <span v-if="hmi.wakeState !== 'off'" class="wake-led" aria-hidden="true"></span>
        <HmiIcon name="mic" :size="20" />
        <span>麦克风</span>
      </button>

      <div class="clock-box hmi-num">
        <span class="clock-time">{{ clockTime }}</span>
        <span class="clock-date">{{ clockDate }}</span>
      </div>
    </div>
  </header>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import { useHmiStore } from '@/hmi/stores/hmi'
import { evaluateLocalizationStatus } from '@/utils/localization'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

const route = useRoute()
const router = useRouter()
const robot = useRobotStore()
const session = useSessionStore()
const hmi = useHmiStore()
const now = ref(new Date())
let timer = 0

const title = computed(() => String(route.meta.title || '首页'))
const showBack = computed(() => route.name !== 'hmi-home')
const vehicleLabel = computed(() => robot.name || session.vehicleId || '未连接')

function goBack() {
  const prev = typeof window.history.state?.back === 'string' ? window.history.state.back : ''
  if (prev.startsWith('/hmi')) {
    router.back()
  } else {
    void router.push({ name: 'hmi-home' })
  }
}

const connTone = computed(() => {
  if (robot.connected) return 'ok'
  if (robot.directOnline) return 'warn'
  return 'danger'
})
const connText = computed(() => {
  if (robot.connected) return '车端在线'
  if (robot.directOnline) return '主控启动中'
  return '车端离线'
})

const faultCount = computed(() => {
  const active = robot.effectiveActiveFaults.length
  const task = robot.connected && robot.faults.taskError ? 1 : 0
  if (active + task > 0) return active + task
  if (!robot.connected) return 0
  return robot.alarm && robot.alarm !== 'normal' ? 1 : 0
})
const hasSevereFault = computed(() => {
  if (robot.effectiveActiveFaults.some((f) => f.code !== 'ERROR0900')) return true
  if (!robot.connected) return false
  if (robot.alarm === 'estop' || robot.alarm === 'lost') return true
  return Boolean(robot.faults.taskError)
})

const locSummary = computed(() =>
  evaluateLocalizationStatus({
    connected: robot.connected,
    localizationMode: robot.localizationMode,
    localizationState: robot.localizationState,
    lastSuccessAtMs: robot.lastLocStateSuccessAtMs,
    score: robot.score,
    alarm: robot.alarm
  })
)
const locText = computed(() => locSummary.value.shortLabel)
const locTone = computed(() => {
  if (locSummary.value.tone === 'ok') return 'ok'
  if (locSummary.value.tone === 'danger') return 'danger'
  if (locSummary.value.tone === 'warn') return 'warn'
  return 'neutral'
})

const batteryPct = computed(() => robot.effectiveBattery)
const batteryFill = computed(() => ((batteryPct.value ?? 0) / 100) * 15.6)
const batteryText = computed(() => (batteryPct.value == null ? '- %' : `${batteryPct.value}%`))
const batteryTone = computed(() => {
  if (robot.charging) return 'ok'
  if (batteryPct.value != null && batteryPct.value < 20) return 'danger'
  if (batteryPct.value != null && batteryPct.value < 35) return 'warn'
  return 'neutral'
})

const holder = computed(() => {
  if (session.iAmHolder) return '本屏控制'
  if (session.siteHolderId) return '调试屏控制'
  return '无人控制'
})
const holderTone = computed(() => {
  if (session.iAmHolder) return 'accent'
  if (session.siteHolderId) return 'warn'
  return 'neutral'
})

const p = (n: number) => String(n).padStart(2, '0')
const clockTime = computed(() => `${p(now.value.getHours())}:${p(now.value.getMinutes())}`)
const clockDate = computed(() => {
  const d = now.value
  const days = '日一二三四五六'
  return `${d.getMonth() + 1}月${d.getDate()}日 周${days[d.getDay()]}`
})

onMounted(() => {
  timer = window.setInterval(() => (now.value = new Date()), 10000)
})
onBeforeUnmount(() => window.clearInterval(timer))
</script>

<style scoped>
.bar {
  height: 76px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 6px 18px;
  background: var(--hmi-surface-1);
  border-bottom: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer);
  z-index: 10;
}

.left {
  display: flex;
  align-items: center;
  min-width: 0;
}

.brand {
  display: flex;
  align-items: center;
  gap: 12px;
}

.brand-emblem {
  position: relative;
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: linear-gradient(145deg, #1e3268 0%, #1d4ed8 100%);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.28),
    0 4px 12px var(--hmi-accent-glow);
  display: grid;
  place-items: center;
}

.emblem-core {
  width: 16px;
  height: 16px;
  border-radius: 5px;
  border: 2.5px solid #ffffff;
  transform: rotate(12deg);
}

.emblem-dot {
  position: absolute;
  top: 5px;
  right: 5px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--hmi-brand-dot);
  box-shadow: 0 0 0 2px rgba(255, 255, 255, 0.85);
}

.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.15;
}

.brand-name {
  font-size: 13px;
  font-weight: 800;
  letter-spacing: 0.14em;
  color: var(--hmi-brand);
}

.brand-veh {
  font-size: 18px;
  font-weight: 700;
  color: var(--hmi-text);
  max-width: 210px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.back-btn {
  min-height: 64px;
  min-width: 64px;
  padding: 0 20px 0 16px;
  border-radius: 14px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 20px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
  box-shadow: var(--hmi-chamfer);
  transition: transform 90ms ease, border-color 140ms ease;
}

.back-btn:active {
  transform: scale(0.96);
  border-color: var(--hmi-accent-border);
}

.meta {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.pill {
  height: 40px;
  padding: 0 13px;
  border-radius: 999px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text-2);
  font-size: 15px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  white-space: nowrap;
}

.pill.ok {
  background: var(--hmi-ok-soft);
  border-color: transparent;
  color: var(--hmi-ok);
}

.pill.warn {
  background: var(--hmi-warn-soft);
  border-color: transparent;
  color: var(--hmi-warn);
}

.manual-pill {
  border-color: var(--hmi-warn);
  font-weight: 800;
}

.pill.danger {
  background: var(--hmi-danger-soft);
  border-color: transparent;
  color: var(--hmi-danger);
}

.pill.accent {
  background: var(--hmi-accent-soft);
  border-color: var(--hmi-accent-border);
  color: var(--hmi-accent);
}

.loc-btn {
  min-height: 46px;
  cursor: pointer;
  font-family: inherit;
  transition: transform 90ms ease;
}
.loc-btn:active {
  transform: scale(0.95);
}

.fault-pill {
  min-height: 46px;
  padding: 0 15px;
  border-radius: 999px;
  border: 1.5px solid var(--hmi-danger);
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
  font-size: 15px;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  cursor: pointer;
  white-space: nowrap;
  transition: transform 90ms ease;
}

.fault-pill.warn {
  border-color: var(--hmi-warn);
  background: var(--hmi-warn-soft);
  color: var(--hmi-warn);
}

.fault-pill:active {
  transform: scale(0.95);
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: currentColor;
}

.status-dot.pulse {
  box-shadow: 0 0 0 3px currentColor;
  opacity: 0.9;
  animation: dot-breathe 2.4s ease-in-out infinite;
}

@keyframes dot-breathe {
  0%, 100% { box-shadow: 0 0 0 0 currentColor; }
  50% { box-shadow: 0 0 0 4px transparent; }
}

@media (prefers-reduced-motion: reduce) {
  .status-dot.pulse {
    animation: none;
  }
}

.bat-svg {
  width: 24px;
  height: 14px;
  flex-shrink: 0;
}

.charge-bolt {
  margin-left: -3px;
}

.mic-btn {
  min-height: 64px;
  min-width: 64px;
  padding: 0 18px;
  border-radius: 16px;
  border: 1px solid var(--hmi-accent-border);
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
  font-size: 17px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  white-space: nowrap;
  box-shadow: var(--hmi-chamfer);
  transition: transform 90ms ease, background-color 140ms ease;
}

.mic-btn:active {
  transform: scale(0.95);
  background: var(--hmi-accent);
  color: var(--hmi-accent-text);
}

.wake-led {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #22c55e;
  box-shadow: 0 0 0 3px rgba(34, 197, 94, 0.22);
}

.clock-box {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  justify-content: center;
  padding-left: 6px;
  border-left: 1px solid var(--hmi-line);
  line-height: 1.15;
  white-space: nowrap;
}

.clock-time {
  font-size: 22px;
  font-weight: 700;
  color: var(--hmi-text);
  letter-spacing: 0.02em;
}

.clock-date {
  font-size: 13px;
  font-weight: 500;
  color: var(--hmi-muted);
}
</style>
