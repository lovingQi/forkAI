<template>
  <div class="page">
    <div v-if="items.length" class="list">
      <article
        v-for="(item, index) in items"
        :key="index"
        class="card"
        :class="[`st-${tone(item.status)}`, { expandable: hasFailureInfo(item), expanded: expandedIndex === index }]"
        @click="toggleExpand(index, item)"
      >
        <div class="row">
          <div class="main">
            <div class="top">
              <h2>{{ item.flowName || item.flowId }}</h2>
              <span class="src-chip" :class="{ external: item.source === 'external' }">{{ sourceChip(item.source) }}</span>
            </div>
            <div class="sub hmi-num">
              <span><HmiIcon name="clock" :size="15" /> {{ when(item.startedTs) || '-' }}</span>
              <span v-if="duration(item)" class="dur-pill">耗时 {{ duration(item) }}</span>
            </div>
            <div v-if="item.status === 'failed' && hasFailureInfo(item)" data-testid="hmi-history-fail-reason" class="fail-brief">
              <span class="fail-code hmi-mono">{{ failureOf(item).code }}</span>
              <span class="fail-title">{{ failureOf(item).title }}</span>
              <span v-if="failureOf(item).nodeLabel" class="fail-step">· 步骤：{{ failureOf(item).nodeLabel }}</span>
              <span class="fail-toggle">{{ expandedIndex === index ? '收起' : '查看排查' }}</span>
            </div>
          </div>
          <span class="status-pill" :class="tone(item.status)">
            {{ resultText(item.status) }}
          </span>
        </div>

        <div v-if="expandedIndex === index && hasFailureInfo(item)" data-testid="hmi-history-fail-detail" class="fail-detail">
          <div class="fd-meta">
            <span>分类：<b>{{ failureOf(item).category }}</b></span>
            <span>来源：<b>{{ sourceLabel(failureOf(item).source) }}</b></span>
            <span v-if="failureOf(item).nodeLabel">失败步骤：<b>{{ failureOf(item).nodeLabel }}</b></span>
          </div>
          <p v-if="failureOf(item).detail && failureOf(item).detail !== failureOf(item).title" class="fd-raw">
            原始说明：{{ failureOf(item).detail }}
          </p>
          <div class="fd-guide">
            <HmiIcon name="diag" :size="17" />
            <span>排查建议：{{ failureOf(item).suggestion }}</span>
          </div>
        </div>
      </article>
    </div>

    <div v-else class="empty hmi-panel">
      <HmiIcon name="history" :size="48" class="empty-ico" />
      <p>还没有任务执行记录</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { getHmiHistory } from '@/hmi/api/hmi'
import { useTraceStore } from '@/stores/trace'
import { sourceLabel } from '@/utils/faults'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

const trace = useTraceStore()
const items = ref<Array<Record<string, any>>>([])
const expandedIndex = ref<number | null>(null)

function sourceChip(src?: string) {
  if (src === 'hmi') return '车载屏'
  if (src === 'external') return '外部调度'
  return '后台'
}

function hasFailureInfo(item: Record<string, any>) {
  return Boolean(item.failure && typeof item.failure === 'object' && item.failure.code)
}

function failureOf(item: Record<string, any>) {
  const f = item.failure || {}
  return {
    code: String(f.code || ''),
    title: String(f.title || f.code || '执行失败'),
    category: String(f.category || '任务执行'),
    source: String(f.source || 'forkai'),
    detail: String(f.detail || ''),
    suggestion: String(f.suggestion || '请检查车体与任务配置后重试'),
    nodeLabel: String(f.nodeLabel || item.failedNodeId || '')
  }
}

function toggleExpand(index: number, item: Record<string, any>) {
  if (!hasFailureInfo(item)) return
  expandedIndex.value = expandedIndex.value === index ? null : index
}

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

async function refresh() {
  items.value = await getHmiHistory(50)
}

onMounted(() => {
  void refresh()
})

watch(
  () => trace.mission?.endedTs,
  (ended, prev) => {
    if (ended && ended !== prev) {
      void refresh()
    }
  }
)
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
  flex-direction: column;
  gap: 12px;
}

.card.expandable {
  cursor: pointer;
}

.row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.fail-brief {
  margin-top: 2px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 15px;
  color: var(--hmi-danger);
  font-weight: 700;
}

.fail-code {
  padding: 2px 9px;
  border-radius: 7px;
  background: var(--hmi-danger-soft);
  border: 1px solid var(--hmi-danger);
  font-size: 13px;
  font-weight: 800;
}

.fail-step {
  color: var(--hmi-text-2);
  font-weight: 600;
}

.fail-toggle {
  padding: 2px 10px;
  border-radius: 999px;
  background: var(--hmi-surface-inset);
  color: var(--hmi-accent);
  font-size: 13px;
  font-weight: 700;
}

.fail-detail {
  padding: 14px 16px;
  border-radius: 14px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.fd-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  font-size: 14px;
  color: var(--hmi-muted);
}

.fd-meta b {
  color: var(--hmi-text);
  font-weight: 700;
}

.fd-raw {
  margin: 0;
  font-size: 15px;
  color: var(--hmi-text-2);
  line-height: 1.45;
  word-break: break-word;
}

.fd-guide {
  padding: 10px 13px;
  border-radius: 12px;
  background: var(--hmi-warn-soft);
  border: 1px solid var(--hmi-warn);
  color: var(--hmi-text);
  font-size: 15px;
  font-weight: 700;
  line-height: 1.45;
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.fd-guide :deep(.hmi-icon) {
  color: var(--hmi-warn);
  margin-top: 2px;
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

.src-chip.external {
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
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
