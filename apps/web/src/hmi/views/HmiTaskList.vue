<template>
  <div class="page">
    <article v-for="flow in flows" :key="flow.id" class="card">
      <h2>{{ flow.name }}</h2>
      <p>{{ sourceOf(flow) }} · {{ stepText(flow) }} · {{ timeText(flow.updatedTs) }}</p>
      <div class="ops">
        <button class="hmi-btn primary" type="button" @click="run(flow)">执行</button>
        <button class="hmi-btn" type="button" :disabled="!editable(flow)" @click="edit(flow)">编辑</button>
        <button class="hmi-btn danger" type="button" @click="remove(flow)">删除</button>
      </div>
    </article>
    <p v-if="!flows.length">还没有任务</p>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { deleteFlow, listFlows, startFlow, type FlowSummary } from '@/api/flows'
import { useHmiStore } from '@/hmi/stores/hmi'

const router = useRouter()
const hmi = useHmiStore()
const box = { confirmButtonText: '确定', cancelButtonText: '取消' }
const flows = ref<FlowSummary[]>([])

function sourceOf(flow: FlowSummary) {
  return flow.meta?.source === 'hmi' ? '车载屏' : '后台'
}
function editable(flow: FlowSummary) {
  return flow.meta?.source === 'hmi' && Array.isArray(flow.meta?.steps)
}
function stepText(flow: FlowSummary) {
  const steps = Array.isArray(flow.meta?.steps) ? flow.meta.steps.length : flow.nodes
  const loops = flow.meta?.loops || 1
  return `${steps} 步 · 循环 ${loops} 次`
}
function timeText(ts?: number) {
  if (!ts) return ''
  const d = new Date(ts)
  return `${d.getMonth() + 1}/${d.getDate()} ${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`
}

async function ensureUnlock() {
  if (hmi.canEdit) return true
  try {
    const { value } = await ElMessageBox.prompt('请输入车载屏密码', '需要解锁', box)
    await hmi.verifyPassword(value || '')
    return true
  } catch (e: any) {
    if (e === 'cancel' || e === 'close') return false
    ElMessage.error('密码不正确')
    return false
  }
}

async function run(flow: FlowSummary) {
  await ElMessageBox.confirm(`执行「${flow.name}」？确认周围无人。`, '执行', box)
  await startFlow(flow.id)
  router.push('/hmi')
}
async function edit(flow: FlowSummary) {
  if (!(await ensureUnlock())) return
  router.push(`/hmi/tasks/${flow.id}`)
}
async function remove(flow: FlowSummary) {
  if (!(await ensureUnlock())) return
  await ElMessageBox.confirm(`删除「${flow.name}」？`, '删除', box)
  await deleteFlow(flow.id)
  flows.value = flows.value.filter((item) => item.id !== flow.id)
}

onMounted(async () => {
  flows.value = await listFlows()
})
</script>

<style scoped>
.page { padding: 16px; display: flex; flex-direction: column; gap: 12px; overflow: auto; }
.card { background: var(--hmi-card); border-radius: 16px; padding: 16px; }
.card h2 { margin: 0 0 8px; font-size: 22px; }
.card p { margin: 0 0 12px; color: var(--hmi-muted); }
.ops { display: flex; gap: 12px; }
</style>
