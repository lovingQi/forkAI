<template>
  <div class="page">
    <article v-for="(item, index) in items" :key="index" class="card">
      <h2>{{ item.flowName || item.flowId }}</h2>
      <p>{{ item.source === 'hmi' ? '车载屏' : '后台' }} · {{ resultText(item.status) }} · {{ when(item.startedTs) }} · {{ duration(item) }}</p>
    </article>
    <p v-if="!items.length">还没有记录</p>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getHmiHistory } from '@/hmi/api/hmi'

const items = ref<Array<Record<string, any>>>([])

function resultText(status: string) {
  if (status === 'succeeded') return '完成'
  if (status === 'failed') return '失败'
  if (status === 'cancelled') return '已取消'
  return status || ''
}
function when(ts?: number) {
  if (!ts) return ''
  const d = new Date(ts)
  return `${d.getMonth() + 1}/${d.getDate()} ${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`
}
function duration(item: Record<string, any>) {
  if (!item.startedTs || !item.endedTs) return ''
  const sec = Math.max(0, Math.round((item.endedTs - item.startedTs) / 1000))
  return `${sec} 秒`
}

onMounted(async () => {
  items.value = await getHmiHistory(50)
})
</script>

<style scoped>
.page { padding: 16px; display: flex; flex-direction: column; gap: 12px; overflow: auto; }
.card { background: var(--hmi-card); border-radius: 16px; padding: 16px; }
.card h2 { margin: 0 0 8px; font-size: 22px; }
.card p { margin: 0; color: var(--hmi-muted); }
</style>
