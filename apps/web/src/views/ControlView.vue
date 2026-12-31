<template>
  <div class="control" :class="{ 'map-collapsed': isNarrow && mapCollapsed }">
    <div v-show="!isNarrow || !mapCollapsed" class="map">
      <CanvasView :show-map="true" :show-avoid-box="true" :enable-fpv="!isNarrow" enable-route-nav />
    </div>
    <aside class="side">
      <div class="status">
        <span>速度 {{ speed }} mm/s</span>
        <span data-testid="control-auto-mode" :class="{ warn: robot.isManualMode, ok: robot.autoMode === true }">{{ autoModeText }}</span>
        <span>{{ consoleStore.status?.avoidEnabled === false ? '避障关' : '避障开' }}</span>
        <span>{{ consoleStore.status?.forkBusy ? '货叉动作中' : '货叉空闲' }}</span>
        <span>{{ consoleStore.status?.estopLatched ? '急停锁定' : '未急停' }}</span>
        <button v-if="isNarrow" type="button" class="map-toggle" @click="mapCollapsed = !mapCollapsed">
          {{ mapCollapsed ? '展开地图' : '收起地图' }}
        </button>
      </div>
      <div class="body">
        <div v-if="robot.isManualMode" data-testid="control-manual-banner" class="manual-banner" role="alert">
          当前车辆处于手动模式，无法响应远程点动与货叉指令，请将车身开关切回自动模式
        </div>
        <template v-if="session.iAmHolder">
          <div class="drive-mode-tabs" role="tablist" aria-label="手动操作模式">
            <button
              type="button"
              role="tab"
              :aria-selected="driveMode === 'pad'"
              class="mode-tab"
              :class="{ active: driveMode === 'pad' }"
              data-testid="control-mode-pad"
              @click="driveMode = 'pad'"
            >
              按键点动
            </button>
            <button
              type="button"
              role="tab"
              :aria-selected="driveMode === 'gyro-sandbox'"
              class="mode-tab"
              :class="{ active: driveMode === 'gyro-sandbox' }"
              data-testid="control-mode-gyro"
              @click="driveMode = 'gyro-sandbox'"
            >
              陀螺仪体感
            </button>
          </div>
          <DrivePad v-if="driveMode === 'pad'" :disabled="padOff" :trans="speed" @stop="onSoftStop" />
          <GyroDriveSandbox
            v-else
            :max-trans="speed"
            :disabled="padOff"
            :avoid-enabled="avoidOn"
            :manual-mode="robot.isManualMode"
            :has-site="session.iAmHolder"
            :gyro-limits="consoleStore.status?.limits.gyro"
            @stop="onSoftStop"
          />
          <div class="speed">
            <span>速度</span>
            <el-slider v-model="speed" :min="limits.min" :max="speedMax" :step="limits.step" />
          </div>
          <div class="avoid">
            <span>避障</span>
            <el-switch :model-value="avoidOn" :disabled="!!consoleStore.status?.chassisMoving" @change="onAvoid" />
            <span class="hint">关闭需确认，并限制在 {{ limits.unsafeMax }} mm/s。松开或离开页面后恢复。</span>
          </div>
          <ForkPanel :disabled="!!consoleStore.status?.chassisMoving || !!consoleStore.status?.estopLatched" />
          <el-button @click="onSoftStop">停止</el-button>
        </template>
        <div v-else class="mask">
          <p>当前没有控制权</p>
          <el-button type="primary" @click="openSite">现场解锁</el-button>
        </div>
      </div>
    </aside>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import CanvasView from '@/components/CanvasView.vue'
import DrivePad from '@/components/control/DrivePad.vue'
import GyroDriveSandbox from '@/components/control/GyroDriveSandbox.vue'
import ForkPanel from '@/components/control/ForkPanel.vue'
import { consoleAvoid, consoleDriveStop, consoleErrorMessage, consoleStop } from '@/api/console'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
const consoleStore = useConsoleStore()
const robot = useRobotStore()
const speed = ref(500)
const driveMode = ref<'pad' | 'gyro-sandbox'>('pad')
const isNarrow = ref(window.innerWidth < 900)
const mapCollapsed = ref(false)
const autoModeText = computed(() => {
  if (robot.autoMode === false) return '手动模式'
  if (robot.autoMode === true) return '自动模式'
  return '手自动未知'
})
const limits = computed(() => consoleStore.status?.limits.trans || { min: 100, max: 1000, step: 50, default: 500, unsafeMax: 300 })
const avoidOn = computed(() => consoleStore.status?.avoidEnabled !== false)
const speedMax = computed(() => (avoidOn.value ? limits.value.max : limits.value.unsafeMax))
const padOff = computed(() => !!consoleStore.status?.estopLatched || !!consoleStore.status?.forkBusy)
watch(speedMax, (max) => {
  if (speed.value > max) speed.value = max
})

function openSite() {
  window.dispatchEvent(new Event('forkai-open-site'))
}
async function onAvoid(enabled: boolean) {
  try {
    if (!enabled) {
      await ElMessageBox.confirm('关闭避障后仅允许低速，松手即恢复。确认关闭？', '关闭避障', {
        type: 'warning',
        confirmButtonText: '确定',
        cancelButtonText: '取消'
      })
    }
    await consoleAvoid(enabled, !enabled)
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
function onResize() {
  isNarrow.value = window.innerWidth < 900
}
onMounted(async () => {
  window.addEventListener('resize', onResize)
  try {
    const status = await consoleStore.loadStatus()
    speed.value = status.limits.trans.default
  } catch {
    /* 状态稍后再由事件补上 */
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  consoleDriveStop().catch(() => {})
})
</script>

<style scoped>
.control { height: 100%; display: grid; grid-template-columns: 1fr 420px; min-height: 0; overflow: hidden; }
.map { min-width: 0; min-height: 0; position: relative; overflow: hidden; }
.side { border-left: 1px solid var(--hud-line, rgba(182, 255, 59, 0.22)); display: flex; flex-direction: column; min-height: 0; overflow: hidden; }
.status { flex: none; display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; padding: 8px 10px; font-size: 12px; color: var(--hud-muted, #7f8f84); }
.status .ok { color: var(--hud-done); font-weight: 600; }
.status .warn { color: var(--hud-warn); font-weight: 700; }
.manual-banner {
  padding: 8px 10px;
  border: 1px solid rgba(245, 158, 11, 0.7);
  background: rgba(245, 158, 11, 0.14);
  color: #fbbf24;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.4;
}
.map-toggle {
  margin-left: auto;
  border: 1px solid var(--hud-line-strong, rgba(182, 255, 59, 0.5));
  background: transparent;
  color: var(--hud-accent, #b6ff3b);
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 4px;
  cursor: pointer;
}
.body {
  position: relative;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  -webkit-overflow-scrolling: touch;
  overscroll-behavior: contain;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.drive-mode-tabs {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
}
.mode-tab {
  min-height: 36px;
  border: 1px solid var(--hud-line);
  background: var(--hud-surface-inset);
  color: var(--hud-muted);
  font-size: 13px;
  font-weight: 600;
  border-radius: var(--hud-radius-sm, 5px);
  cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease, color 140ms ease;
}
.mode-tab:hover:not(.active) {
  background: var(--hud-surface-hover);
  color: var(--hud-text);
}
.mode-tab.active {
  border-color: var(--hud-accent);
  background: var(--hud-accent-soft);
  color: var(--hud-accent);
}
.speed, .avoid { display: grid; grid-template-columns: 48px 1fr; gap: 8px; align-items: center; }
.hint { grid-column: 1 / -1; color: var(--hud-muted); font-size: 12px; }
.mask {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  align-content: center;
  gap: 12px;
  background: var(--hud-panel);
  backdrop-filter: blur(6px);
  color: var(--hud-text);
  font-weight: 600;
}
@media (max-width: 1199px) {
  .control { grid-template-columns: 1fr 350px; }
}
@media (max-width: 899px) {
  .control { display: flex; flex-direction: column; }
  .map { height: 180px; flex: none; }
  .control.map-collapsed .map { height: 0; }
  .side { border-left: 0; border-top: 1px solid var(--hud-line, rgba(182, 255, 59, 0.22)); flex: 1; min-height: 0; }
  .status { padding: 6px 10px; gap: 4px 8px; }
  .body { padding: 10px 10px 24px; gap: 12px; }
}
</style>
