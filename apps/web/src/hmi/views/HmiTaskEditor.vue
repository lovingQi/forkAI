<template>
  <div class="page">
    <label>名称<input v-model="name" maxlength="32" /></label>
    <article v-for="(step, index) in steps" :key="index" class="step">
      <HmiPointPicker v-model="step.point" />
      <select v-model="step.action">
        <option value="none">到点后不动作</option>
        <option value="get_pallet">取栈板</option>
        <option value="fork">货叉升降</option>
      </select>
      <input v-if="step.action === 'fork'" v-model.number="step.forkPos" type="number" placeholder="叉高毫米" />
      <select v-model.number="step.dwell">
        <option :value="0">不停留</option>
        <option :value="10">停留 10 秒</option>
        <option :value="30">停留 30 秒</option>
        <option :value="60">停留 60 秒</option>
        <option :value="-1">一直等待</option>
      </select>
      <div class="ops">
        <button type="button" class="hmi-btn" @click="move(index, -1)">上移</button>
        <button type="button" class="hmi-btn" @click="move(index, 1)">下移</button>
        <button type="button" class="hmi-btn danger" @click="steps.splice(index, 1)">删除</button>
      </div>
    </article>
    <button type="button" class="hmi-btn" @click="steps.push({ point: '', action: 'none', forkPos: 120, dwell: 0 })">加一步</button>
    <label>循环次数<input v-model.number="loops" type="number" min="1" max="20" /></label>
    <label>
      结束后
      <select v-model="endAction">
        <option value="none">停在原地</option>
        <option value="standby">返回待机点</option>
        <option value="charge">返回充电桩</option>
      </select>
    </label>
    <button type="button" class="hmi-btn primary" @click="save">保存</button>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { createFlow, getFlow, updateFlow } from '@/api/flows'
import HmiPointPicker from '@/hmi/components/HmiPointPicker.vue'
import { compileTask, type HmiStep } from '@/hmi/taskCompiler'
import { useConsoleStore } from '@/stores/console'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useRobotStore } from '@/stores/robot'

const route = useRoute()
const router = useRouter()
const hmi = useHmiStore()
const consoleStore = useConsoleStore()
const robot = useRobotStore()
const box = { confirmButtonText: '确定', cancelButtonText: '取消' }
const name = ref('')
const steps = ref<HmiStep[]>([])
const loops = ref(1)
const endAction = ref<'none' | 'charge' | 'standby'>('none')
const createdTs = ref(Date.now())
const flowId = ref('')

function move(index: number, delta: number) {
  const next = index + delta
  if (next < 0 || next >= steps.value.length) return
  const [item] = steps.value.splice(index, 1)
  steps.value.splice(next, 0, item)
}

async function save() {
  if (!name.value.trim() || name.value.trim().length > 32) {
    ElMessage.warning('名称需要 1 到 32 个字')
    return
  }
  const limits = consoleStore.status?.limits?.forkLift
  for (const step of steps.value) {
    if (step.action !== 'fork' || !limits || step.forkPos == null) continue
    step.forkPos = Math.min(limits.max, Math.max(limits.min, step.forkPos))
    const current = Number(robot.forkInfo?.fork_height ?? step.forkPos)
    if (Math.abs(step.forkPos - current) > limits.confirmThreshold) {
      await ElMessageBox.confirm(`叉高将调到 ${step.forkPos} 毫米`, '确认货叉', box)
    }
  }
  const built = compileTask({
    name: name.value.trim(),
    steps: steps.value,
    loops: loops.value,
    endAction: endAction.value,
    standbyPoint: hmi.settings.standbyPoint,
    createdTs: createdTs.value
  })
  if (!built.flow) {
    ElMessage.warning(built.error || '无法保存')
    return
  }
  if (flowId.value) await updateFlow(flowId.value, built.flow)
  else await createFlow(built.flow)
  ElMessage.success('已保存')
  router.push('/hmi/tasks')
}

onMounted(async () => {
  const id = String(route.params.id || '')
  if (!id) return
  const flow = await getFlow(id)
  if (flow.meta?.source !== 'hmi' || !Array.isArray(flow.meta?.steps)) {
    ElMessage.warning('这个任务只能在后台编辑')
    router.replace('/hmi/tasks')
    return
  }
  flowId.value = id
  name.value = flow.name
  steps.value = flow.meta.steps
  loops.value = flow.meta.loops || 1
  endAction.value = flow.meta.endAction || 'none'
  createdTs.value = flow.meta.createdTs || Date.now()
})
</script>

<style scoped>
.page { padding: 16px; display: flex; flex-direction: column; gap: 12px; overflow: auto; }
.step { background: var(--hmi-card); border-radius: 16px; padding: 12px; display: flex; flex-direction: column; gap: 8px; }
.ops { display: flex; gap: 8px; }
label { display: flex; flex-direction: column; gap: 8px; }
input, select { min-height: 64px; font-size: 18px; border-radius: 12px; border: 1px solid var(--hmi-line); padding: 0 12px; }
</style>
