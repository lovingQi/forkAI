<template>
  <div class="manual">
    <div class="map-frame">
      <CanvasView :show-map="true" :show-avoid-box="true" enable-route-nav />
    </div>

    <aside class="deck hmi-panel">
      <template v-if="session.iAmHolder">
        <div class="deck-head">
          <span class="holder-pill">
            <span class="dot"></span>
            <span>本屏控制中</span>
          </span>
          <button class="hmi-btn rel-btn" type="button" @click="release">
            <HmiIcon name="unlock" :size="18" />
            <span>释放控制权</span>
          </button>
        </div>

        <div v-if="robot.isManualMode" data-testid="hmi-manual-mode-banner" class="manual-warn" role="alert">
          <HmiIcon name="manual" :size="18" />
          <span>当前车辆处于手动模式，屏幕点动与货叉指令无法执行，请先将车身开关切回自动模式</span>
        </div>

        <DrivePad :disabled="padOff" :trans="speed" @stop="onSoftStop" />

        <div class="speed-card">
          <div class="speed-head">
            <span class="card-label">点动速度</span>
            <strong class="speed-val hmi-num">{{ speed }} <span>mm/s</span></strong>
          </div>
          <input v-model.number="speed" type="range" :min="limits.min" :max="speedMax" :step="limits.step" />
          <div class="speed-presets">
            <button
              v-for="preset in speedPresets"
              :key="preset.label"
              type="button"
              class="preset-chip hmi-num"
              :class="{ on: speed === preset.val }"
              @click="speed = preset.val"
            >
              {{ preset.label }} {{ preset.val }}
            </button>
          </div>
        </div>

        <button
          class="avoid-card"
          :class="avoidOn ? 'is-on' : 'is-off'"
          type="button"
          :disabled="!!consoleStore.status?.chassisMoving"
          @click="toggleAvoid"
        >
          <span class="avoid-ico">
            <HmiIcon :name="avoidOn ? 'shield-ok' : 'shield-off'" :size="24" />
          </span>
          <span class="avoid-copy">
            <strong>{{ avoidOn ? '避障开' : '避障关' }}</strong>
            <span aria-hidden="true">{{ avoidOn ? '激光雷达安全避障保护已启用' : '仅限低速点动，松手后自动恢复' }}</span>
          </span>
          <span class="avoid-pill" aria-hidden="true">{{ avoidOn ? 'ON' : 'OFF' }}</span>
        </button>

        <ForkPanel :disabled="!!consoleStore.status?.chassisMoving || !!consoleStore.status?.estopLatched" />

        <button class="hmi-btn danger stop-bar" type="button" @click="onSoftStop">
          <HmiIcon name="stop" :size="22" />
          <span>停止</span>
        </button>
      </template>

      <div v-else class="locked">
        <span class="lock-ico"><HmiIcon name="lock" :size="44" /></span>
        <h3>当前没有控制权</h3>
        <p>获取本屏控制权后可进行八方向点动与货叉操作</p>
        <button class="hmi-btn primary take-btn" type="button" @click="take">
          <HmiIcon name="control" :size="22" />
          <span>获取控制权</span>
        </button>
      </div>
    </aside>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import CanvasView from '@/components/CanvasView.vue'
import DrivePad from '@/components/control/DrivePad.vue'
import ForkPanel from '@/components/control/ForkPanel.vue'
import HmiIcon from '@/hmi/components/HmiIcon.vue'
import { consoleAvoid, consoleDriveStop, consoleErrorMessage, consoleStop } from '@/api/console'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
const consoleStore = useConsoleStore()
const robot = useRobotStore()
const speed = ref(500)
const box = { confirmButtonText: '确定', cancelButtonText: '取消' }
const limits = computed(() => consoleStore.status?.limits.trans || { min: 100, max: 1000, step: 50, default: 500, unsafeMax: 300 })
const avoidOn = computed(() => consoleStore.status?.avoidEnabled !== false)
const speedMax = computed(() => (avoidOn.value ? limits.value.max : limits.value.unsafeMax))
const padOff = computed(() => !!consoleStore.status?.estopLatched || !!consoleStore.status?.forkBusy)

const speedPresets = computed(() => {
  const min = limits.value.min
  const max = speedMax.value
  const step = limits.value.step || 50
  const snap = (v: number) => Math.max(min, Math.min(max, Math.round(v / step) * step))
  return [
    { label: '低速', val: snap(Math.min(250, max)) },
    { label: '标准', val: snap(Math.min(limits.value.default, max)) },
    { label: '高速', val: snap(max) }
  ]
})

watch(speedMax, (max) => {
  if (speed.value > max) speed.value = max
})

async function take() {
  try {
    const result = await session.doUnlock({ local: true, force: true })
    if (result === 'held') ElMessage.warning('控制权仍被占用')
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  }
}

async function release() {
  try {
    await consoleDriveStop()
    await session.doEndSite()
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  }
}

async function toggleAvoid() {
  const next = !avoidOn.value
  try {
    if (!next) {
      await ElMessageBox.confirm('关闭避障后仅允许低速，松手即恢复。确认关闭？', '关闭避障', {
        type: 'warning',
        ...box
      })
    }
    await consoleAvoid(next, !next)
    await consoleStore.loadStatus()
  } catch (e: any) {
    if (e === 'cancel' || e === 'close') return
    ElMessage.error(consoleErrorMessage(e))
  }
}

async function onSoftStop() {
  try {
    await consoleStop()
    await consoleStore.loadStatus()
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  }
}

onMounted(async () => {
  try {
    const status = await consoleStore.loadStatus()
    speed.value = status.limits.trans.default
    await session.refreshSite()
  } catch {
    /* 状态稍后由事件补上 */
  }
})

onBeforeUnmount(() => {
  consoleDriveStop().catch(() => {})
})
</script>

<style scoped>
.manual {
  height: 100%;
  display: grid;
  grid-template-columns: 1fr 480px;
  gap: 16px;
  padding: 16px;
  box-sizing: border-box;
  min-height: 0;
}

.map-frame {
  min-width: 0;
  min-height: 0;
  position: relative;
  border-radius: 22px;
  overflow: hidden;
  border: 1px solid var(--hmi-line-strong);
  box-shadow: var(--hmi-shadow);
}

.deck {
  overflow: auto;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
}

.deck-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.holder-pill {
  padding: 8px 14px;
  border-radius: 999px;
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
  font-size: 15px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.holder-pill .dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: currentColor;
}

.rel-btn {
  min-height: 52px;
  padding: 0 16px;
  font-size: 16px;
  border-radius: 14px;
}

.manual-warn {
  padding: 10px 14px;
  border-radius: 14px;
  background: var(--hmi-warn-soft);
  border: 1px solid var(--hmi-warn);
  color: var(--hmi-warn);
  font-size: 14px;
  font-weight: 700;
  line-height: 1.35;
  display: flex;
  align-items: center;
  gap: 8px;
}

.speed-card {
  padding: 14px 16px;
  border-radius: 18px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.speed-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
}

.card-label {
  font-size: 15px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.speed-val {
  font-size: 24px;
  font-weight: 800;
  color: var(--hmi-accent);
}

.speed-val span {
  font-size: 14px;
  color: var(--hmi-muted);
  font-weight: 600;
}

.speed-presets {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}

.preset-chip {
  min-height: 44px;
  border-radius: 12px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-1);
  color: var(--hmi-text-2);
  font-size: 14px;
  font-weight: 700;
  cursor: pointer;
}

.preset-chip.on {
  background: var(--hmi-accent-soft);
  border-color: var(--hmi-accent-border);
  color: var(--hmi-accent);
}

.avoid-card {
  min-height: 68px;
  padding: 12px 16px;
  border-radius: 18px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  display: flex;
  align-items: center;
  gap: 12px;
  text-align: left;
  cursor: pointer;
  box-shadow: var(--hmi-chamfer);
  transition: transform 90ms ease;
}

.avoid-card:active:not(:disabled) {
  transform: scale(0.98);
}

.avoid-card:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.avoid-card.is-off {
  background: var(--hmi-warn-soft);
  border-color: var(--hmi-warn);
}

.avoid-ico {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
  display: grid;
  place-items: center;
  flex-shrink: 0;
}

.avoid-card.is-off .avoid-ico {
  background: var(--hmi-surface-2);
  color: var(--hmi-warn);
}

.avoid-copy {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.avoid-copy strong {
  font-size: 18px;
  font-weight: 800;
}

.avoid-copy span {
  font-size: 13px;
  color: var(--hmi-muted);
}

.avoid-pill {
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 800;
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
}

.avoid-card.is-off .avoid-pill {
  background: var(--hmi-warn);
  color: #18181b;
}

.stop-bar {
  width: 100%;
  min-height: 64px;
  font-size: 20px;
}

.locked {
  margin: auto;
  padding: 24px;
  text-align: center;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
}

.lock-ico {
  width: 84px;
  height: 84px;
  border-radius: 24px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  color: var(--hmi-accent);
  display: grid;
  place-items: center;
}

.locked h3 {
  margin: 0;
  font-size: 23px;
  font-weight: 800;
}

.locked p {
  margin: 0;
  font-size: 16px;
  color: var(--hmi-muted);
  max-width: 300px;
}

.take-btn {
  margin-top: 8px;
  min-width: 220px;
  min-height: 68px;
  font-size: 20px;
}
</style>
