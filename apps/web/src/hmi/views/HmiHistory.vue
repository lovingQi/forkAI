<template>
  <div class="page">
    <div v-if="items.length" class="list">
      <article v-for="(item, index) in items" :key="index" class="card" :class="`st-${tone(item.status)}`">
        <div class="main">
          <div class="top">
            <h2>{{ item.flowName || item.flowId }}</h2>
            <span class="src-chip">{{ item.source === 'hmi' ? '车载屏' : '后台' }}</span>
          </div>
          <div class="sub hmi-num">
            <span><HmiIcon name="clock" :size="15" /> {{ when(item.startedTs) || '-' }}</span>
            <span v-if="duration(item)" class="dur-pill">耗时 {{ duration(item) }}</span>
          </div>
        </div>
        <span class="status-pill" :class="tone(item.status)">
          {{ resultText(item.status) }}
        </span>
      </article>
    </div>

    <div v-else class="empty hmi-panel">
      <HmiIcon name="history" :size="48" class="empty-ico" />
      <p>还没有任务执行记录</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getHmiHistory } from '@/hmi/api/hmi'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

const items = ref<Array<Record<string, any>>>([])

function tone(status: string) {
  if (status === 'succeeded') return 'ok'
  if (status === 'failed') return 'danger'
  return 'muted'
}
function resultText(status: string) {
  if (status === 'succeeded') return '完成'
  if (status === 'failed') return '失败'
  if (status === 'cancelled') return '已取消'
  return status || '-'
}
function when(ts?: number) {
  if (!ts) return ''
  const d = new Date(ts)
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}
function duration(item: Record<string, any>) {
  if (!item.startedTs || !item.endedTs) return ''
  const sec = Math.max(0, Math.round((item.endedTs - item.startedTs) / 1000))
  if (sec >= 60) return `${Math.floor(sec / 60)} 分 ${sec % 60} 秒`
  return `${sec} 秒`
}

onMounted(async () => {
  items.value = await getHmiHistory(50)
})
</script>

<style scoped>
.page {
  height: 100%;
  padding: 18px;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  min-height: 0;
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
  padding: 18px 22px 18px 26px;
  border-radius: 20px;
  background: var(--hmi-surface-2);
  border: 1px solid var(--hmi-line);
  box-shadow: var(--hmi-chamfer), var(--hmi-shadow);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.card::before {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 6px;
  background: var(--hmi-muted);
}

.card.st-ok::before { background: var(--hmi-ok); }
.card.st-danger::before { background: var(--hmi-danger); }

.main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.top {
  display: flex;
  align-items: center;
  gap: 10px;
}

.card h2 {
  margin: 0;
  font-size: 21px;
  font-weight: 800;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.src-chip {
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--hmi-surface-inset);
  color: var(--hmi-muted);
  font-size: 13px;
  font-weight: 700;
  flex-shrink: 0;
}

.sub {
  display: flex;
  align-items: center;
  gap: 14px;
  font-size: 16px;
  color: var(--hmi-muted);
}

.sub span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.dur-pill {
  padding: 3px 10px;
  border-radius: 8px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  color: var(--hmi-text-2);
  font-weight: 600;
}

.status-pill {
  padding: 8px 18px;
  border-radius: 999px;
  font-size: 17px;
  font-weight: 800;
  flex-shrink: 0;
}

.status-pill.ok {
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
}

.status-pill.danger {
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
}

.status-pill.muted {
  background: var(--hmi-surface-inset);
  color: var(--hmi-muted);
}

.empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  color: var(--hmi-muted);
}

.empty-ico { opacity: 0.5; }
.empty p { margin: 0; font-size: 20px; font-weight: 600; }
</style>
