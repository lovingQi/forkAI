<template>
  <div class="page">
    <div class="toolbar">
      <div class="summary hmi-num">
        <span class="count-pill">共 {{ flows.length }} 条任务</span>
        <span class="hint">车载屏与后台创建的任务流均支持直接编辑与执行</span>
      </div>
      <button type="button" class="hmi-btn primary new-btn" @click="router.push('/hmi/tasks/new')">
        <HmiIcon name="plus" :size="20" />
        <span>新建任务</span>
      </button>
    </div>

    <div v-if="flows.length" class="list">
      <article v-for="flow in flows" :key="flow.id" class="card" :class="isHmiSource(flow) ? 'is-hmi' : 'is-web'">
        <div class="card-main">
          <div class="title-row">
            <h2>{{ flow.name }}</h2>
            <span class="src-badge" :class="isHmiSource(flow) ? 'accent' : 'muted'">{{ sourceOf(flow) }}</span>
          </div>
          <div class="meta-row hmi-num">
            <span>{{ stepText(flow) }}</span>
            <span v-if="flow.updatedTs" class="sep">·</span>
            <span v-if="flow.updatedTs">更新于 {{ timeText(flow.updatedTs) }}</span>
          </div>
        </div>
        <div class="ops">
          <button class="hmi-btn primary op-run" type="button" @click="run(flow)">
            <HmiIcon name="play" :size="18" />
            <span>执行</span>
          </button>
          <button class="hmi-btn" type="button" @click="edit(flow)">
            <HmiIcon name="edit" :size="18" />
            <span>编辑</span>
          </button>
          <button class="hmi-btn soft-danger" type="button" @click="remove(flow)">
            <HmiIcon name="trash" :size="18" />
            <span>删除</span>
          </button>
        </div>
      </article>
    </div>

    <div v-else class="empty hmi-panel">
      <HmiIcon name="list" :size="48" class="empty-ico" />
      <p>还没有已保存的任务</p>
      <button type="button" class="hmi-btn primary" @click="router.push('/hmi/tasks/new')">
        <HmiIcon name="plus" :size="20" />
        <span>创建第一个任务</span>
      </button>
    </div>

    <HmiPasswordModal :open="pwdModalOpen" @unlocked="onPwdResolved(true)" @cancel="onPwdResolved(false)" />
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { consoleErrorMessage } from '@/api/console'
import { deleteFlow, listFlows, startFlow, type FlowSummary } from '@/api/flows'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useRobotStore } from '@/stores/robot'
import HmiIcon from '@/hmi/components/HmiIcon.vue'
import HmiPasswordModal from '@/hmi/components/HmiPasswordModal.vue'

const router = useRouter()
const hmi = useHmiStore()
const robot = useRobotStore()
const box = { confirmButtonText: '确定', cancelButtonText: '取消' }
const flows = ref<FlowSummary[]>([])
const pwdModalOpen = ref(false)
let pwdResolver: ((ok: boolean) => void) | null = null

function onPwdResolved(ok: boolean) {
  pwdModalOpen.value = false
  const resolve = pwdResolver
  pwdResolver = null
  resolve?.(ok)
}

function isHmiSource(flow: FlowSummary) {
  return flow.meta?.source === 'hmi'
}
function sourceOf(flow: FlowSummary) {
  return isHmiSource(flow) ? '车载屏' : '后台'
}
function stepText(flow: FlowSummary) {
  const base = `${flow.nodes} 个节点`
  if (flow.meta?.isLoop) {
    const maxIter = Number(flow.meta?.maxIterations || 0)
    return maxIter > 0 ? `${base} · 循环 ${maxIter} 轮` : `${base} · 无限循环`
  }
  const legacyLoops = Number(flow.meta?.loops || 0)
  if (legacyLoops > 1) return `${base} · 循环 ${legacyLoops} 次`
  return base
}
function timeText(ts?: number) {
  if (!ts) return ''
  const d = new Date(ts)
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

async function ensureUnlock() {
  if (hmi.canEdit) return true
  return await new Promise<boolean>((resolve) => {
    pwdResolver = resolve
    pwdModalOpen.value = true
  })
}

async function run(flow: FlowSummary) {
  if (robot.isManualMode) {
    ElMessage.warning('当前处于手动模式，请切回自动模式后再下发指令')
    return
  }
  try {
    await ElMessageBox.confirm(`执行「${flow.name}」？确认周围无人。`, '执行', box)
  } catch {
    return
  }
  try {
    await startFlow(flow.id)
    router.push('/hmi')
  } catch (e: any) {
    ElMessage.error(consoleErrorMessage(e))
  }
}
async function edit(flow: FlowSummary) {
  if (!(await ensureUnlock())) return
  router.push(`/hmi/tasks/${flow.id}`)
}
async function remove(flow: FlowSummary) {
  if (!(await ensureUnlock())) return
  try {
    await ElMessageBox.confirm(`删除「${flow.name}」？`, '删除', box)
  } catch {
    return
  }
  await deleteFlow(flow.id)
  flows.value = flows.value.filter((item) => item.id !== flow.id)
}

onMounted(async () => {
  flows.value = await listFlows()
})
</script>

<style scoped>
.page {
  height: 100%;
  padding: 18px;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 0;
}

.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-shrink: 0;
}

.summary {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

.count-pill {
  padding: 6px 14px;
  border-radius: 999px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  color: var(--hmi-accent);
  font-size: 16px;
  font-weight: 700;
}

.hint {
  font-size: 15px;
  color: var(--hmi-muted);
}

.new-btn {
  min-height: 64px;
  padding: 0 24px;
}

.list {
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.card {
  position: relative;
  overflow: hidden;
  flex-shrink: 0;
  padding: 18px 20px 18px 26px;
  border-radius: 20px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
}

.card::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 6px;
  background: var(--hmi-accent);
}

.card.is-web::before {
  background: var(--hmi-muted);
  opacity: 0.45;
}

.card-main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.title-row {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.card h2 {
  margin: 0;
  font-size: 22px;
  font-weight: 800;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.src-badge {
  padding: 4px 11px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 700;
  flex-shrink: 0;
}

.src-badge.accent {
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
}

.src-badge.muted {
  background: var(--hmi-surface-inset);
  color: var(--hmi-muted);
}

.meta-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 16px;
  color: var(--hmi-muted);
}

.sep {
  opacity: 0.5;
}

.ops {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.op-run {
  min-width: 124px;
}

.empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 16px;
  color: var(--hmi-muted);
}

.empty-ico {
  opacity: 0.5;
}

.empty p {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
}
</style>
