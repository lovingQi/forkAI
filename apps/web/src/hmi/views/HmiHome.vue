<template>
  <div data-testid="hmi-home" class="home">
    <HmiRunningPanel v-if="busy" />
    <template v-else>
      <section class="status">
        <img v-if="top" :src="top" alt="车辆俯视" />
        <ul>
          <li>电量 {{ robot.battery ?? '-' }}%</li>
          <li>叉高 {{ forkHeight }}</li>
          <li>地图 {{ robot.mapName || '-' }}</li>
          <li>状态 {{ robot.status || '-' }}</li>
          <li>告警 {{ alarm }}</li>
        </ul>
      </section>
      <section class="entries">
        <HmiEntryTile mark="快速" label="快速下发" to="/hmi/quick" />
        <HmiEntryTile mark="清单" label="任务清单" to="/hmi/tasks" />
        <HmiEntryTile mark="自定义" label="自定义任务" to="/hmi/tasks/new" />
      </section>
      <nav class="dock">
        <button type="button" @click="goCharge">返回充电桩</button>
        <button type="button" @click="goStandby">返回待机点</button>
        <button type="button" @click="go('/hmi/manual')">手动操作</button>
        <button type="button" @click="go('/hmi/history')">任务记录</button>
        <button type="button" @click="go('/hmi/settings')">更多设置</button>
      </nav>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { runAdhoc } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import { buildQuick } from '@/hmi/quickTemplates'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import { useTraceStore } from '@/stores/trace'
import { vehicleTopImage } from '@/vehicle/topView'
import HmiEntryTile from '@/hmi/components/HmiEntryTile.vue'
import HmiRunningPanel from '@/hmi/components/HmiRunningPanel.vue'

const hmi = useHmiStore()
const box = { confirmButtonText: '确定', cancelButtonText: '取消' }
const robot = useRobotStore()
const session = useSessionStore()
const trace = useTraceStore()
const router = useRouter()
const top = ref('')
const busy = computed(() => {
  const flow = session.flowStatus === 'running' || session.flowStatus === 'paused'
  const voice = trace.mission?.status === 'running' || trace.mission?.status === 'paused'
  return flow || voice
})
const forkHeight = computed(() => {
  const h = robot.forkInfo?.fork_height
  return h == null ? '-' : `${h} mm`
})
const alarm = computed(() => (robot.alarm && robot.alarm !== 'normal' ? robot.alarm : '正常'))

function go(path: string) {
  router.push(path)
}
async function goCharge() {
  try {
    await ElMessageBox.confirm('确认周围无人后返回充电桩？', '返回充电桩', box)
  } catch {
    return
  }
  const built = buildQuick({ template: 'charge', point: '', forkPos: 0, angle: 0, endAction: 'none' })
  try {
    await runAdhoc(built.flow!)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || '下发失败')
  }
}
async function goStandby() {
  if (!hmi.settings.standbyPoint) {
    ElMessage.warning('请先在设置里指定待机点')
    return
  }
  try {
    await ElMessageBox.confirm(`确认周围无人后前往 ${hmi.settings.standbyPoint}？`, '返回待机点', box)
  } catch {
    return
  }
  const built = buildQuick({
    template: 'goto',
    point: hmi.settings.standbyPoint,
    forkPos: 0,
    angle: 0,
    endAction: 'none'
  })
  try {
    await runAdhoc(built.flow!)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || '下发失败')
  }
}

onMounted(async () => {
  try {
    const image = await vehicleTopImage()
    top.value = image.src
  } catch {
    top.value = ''
  }
})
</script>

<style scoped>
.home { height: 100%; display: grid; grid-template-columns: 360px 1fr; grid-template-rows: 1fr auto; gap: 16px; padding: 16px; }
.status, .entries { background: var(--hmi-card); border-radius: 24px; box-shadow: var(--hmi-shadow); }
.status { grid-row: 1 / 3; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; }
.status img { width: 180px; }
.status ul { list-style: none; margin: 0; padding: 0; line-height: 1.8; }
.entries { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; padding: 16px; align-items: center; }
.dock { grid-column: 2; display: flex; gap: 12px; }
.dock button { flex: 1; min-height: 64px; border: 0; border-radius: 16px; background: var(--hmi-card); color: var(--hmi-text); font-size: 18px; }
</style>
