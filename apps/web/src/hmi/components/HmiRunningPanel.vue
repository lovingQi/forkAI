<template>
  <section data-testid="hmi-running" class="run">
    <p class="name">{{ trace.mission?.title || '任务执行中' }}</p>
    <h1>{{ current }}</h1>
    <HmiStepBar :steps="trace.mission?.steps || []" />
    <div class="ops">
      <button class="hmi-btn" type="button" :disabled="!flowBusy" @click="act('pause')">暂停</button>
      <button class="hmi-btn" type="button" :disabled="!flowBusy" @click="act('resume')">继续</button>
      <button v-if="waiting" class="hmi-btn primary" type="button" @click="act('proceed')">继续</button>
      <button class="hmi-btn danger" type="button" :disabled="!flowBusy" @click="act('cancel')">取消</button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { cancelFlow, getFlow, pauseFlow, proceedFlow, resumeFlow } from '@/api/flows'
import { useSessionStore } from '@/stores/session'
import { useTraceStore } from '@/stores/trace'
import HmiStepBar from './HmiStepBar.vue'

const session = useSessionStore()
const trace = useTraceStore()
const waitForever = ref(false)
const flowBusy = computed(() => session.flowStatus === 'running' || session.flowStatus === 'paused')
const current = computed(() => {
  const steps = trace.mission?.steps || []
  const hit = steps.find((s) => s.status === 'running' || s.status === 'paused')
  return hit?.label || trace.caption?.msg || '正在执行'
})
const waiting = computed(() => flowBusy.value && session.flowStatus === 'running' && waitForever.value)

async function refreshWait() {
  waitForever.value = false
  if (!session.flowId || !session.currentNodeId) return
  try {
    const flow = await getFlow(session.flowId)
    const node = flow.nodes.find((n) => n.id === session.currentNodeId)
    waitForever.value = node?.type === 'wait' && node.params?.time === -1
  } catch {
    waitForever.value = false
  }
}

async function act(kind: 'pause' | 'resume' | 'cancel' | 'proceed') {
  try {
    if (kind === 'pause') await pauseFlow()
    if (kind === 'resume') await resumeFlow()
    if (kind === 'cancel') await cancelFlow()
    if (kind === 'proceed') await proceedFlow()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || e?.message || '操作失败')
  }
}

onMounted(refreshWait)
watch(() => [session.flowId, session.currentNodeId, session.flowStatus], refreshWait)
</script>

<style scoped>
.run { height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 24px; }
.name { margin: 0; color: var(--hmi-muted); }
h1 { margin: 0; font-size: 48px; text-align: center; }
.ops { display: flex; gap: 16px; }
</style>
