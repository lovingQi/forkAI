<template>
  <div class="manual">
    <div class="map">
      <CanvasView :show-map="true" :show-avoid-box="true" enable-route-nav />
    </div>
    <aside>
      <template v-if="session.iAmHolder">
        <DrivePad :disabled="padOff" :trans="speed" @stop="onSoftStop" />
        <label class="speed">速度 {{ speed }} mm/s
          <input v-model.number="speed" type="range" :min="limits.min" :max="speedMax" :step="limits.step" />
        </label>
        <button class="hmi-btn" type="button" :disabled="!!consoleStore.status?.chassisMoving" @click="toggleAvoid">
          {{ avoidOn ? '避障开' : '避障关' }}
        </button>
        <ForkPanel :disabled="!!consoleStore.status?.chassisMoving || !!consoleStore.status?.estopLatched" />
        <div class="ops">
          <button class="hmi-btn danger" type="button" @click="onSoftStop">停止</button>
          <button class="hmi-btn" type="button" @click="release">释放控制权</button>
        </div>
      </template>
      <div v-else class="locked">
        <p>当前没有控制权</p>
        <button class="hmi-btn primary" type="button" @click="take">获取控制权</button>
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
import { consoleAvoid, consoleDriveStop, consoleErrorMessage, consoleStop } from '@/api/console'
import { useConsoleStore } from '@/stores/console'
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
const consoleStore = useConsoleStore()
const speed = ref(500)
const box = { confirmButtonText: '确定', cancelButtonText: '取消' }
const limits = computed(() => consoleStore.status?.limits.trans || { min: 100, max: 1000, step: 50, default: 500, unsafeMax: 300 })
const avoidOn = computed(() => consoleStore.status?.avoidEnabled !== false)
const speedMax = computed(() => (avoidOn.value ? limits.value.max : limits.value.unsafeMax))
const padOff = computed(() => !!consoleStore.status?.estopLatched || !!consoleStore.status?.forkBusy)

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
.manual { height: 100%; display: grid; grid-template-columns: 1fr 460px; min-height: 0; }
.map { min-width: 0; min-height: 0; position: relative; }
aside {
  overflow: auto;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  background: var(--hmi-card);
}
.speed { display: flex; flex-direction: column; gap: 8px; }
.ops { display: flex; gap: 12px; }
.locked { margin: auto; text-align: center; display: grid; gap: 16px; }
</style>
