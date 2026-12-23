<template>
  <div class="task-node" :class="[`st-${effectiveStatus}`, { 'is-selected': selected, 'is-hmi': themeVariant === 'hmi' }]">
    <Handle type="target" :position="Position.Left" />
    <div v-if="isEntry" class="entry-pill" title="流程起点">起点</div>
    <el-tooltip
      v-if="warnings?.length"
      placement="top"
      :content="warnings.join('；')"
    >
      <span class="warn-pill" aria-label="参数告警">!</span>
    </el-tooltip>

    <div class="shell">
      <div class="inner">
        <el-icon class="icon"><component :is="iconName" /></el-icon>
        <div class="meta">
          <div class="label">{{ data.label }}</div>
          <div class="summary">{{ summary }}</div>
        </div>
        <span class="badge">{{ badge }}</span>
      </div>
      <el-tooltip
        v-if="failure"
        placement="bottom"
        :content="failureTooltip"
      >
        <div class="fail-bar">
          <span class="fail-code">{{ failure.code }}</span>
          <span class="fail-msg">{{ failure.title || failure.detail }}</span>
        </div>
      </el-tooltip>
    </div>
    <Handle type="source" :position="Position.Right" />
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Handle, Position } from '@vue-flow/core'
import type { FlowFailure } from '@/utils/faults'

const props = defineProps<{
  data: any
  selected?: boolean
  isEntry?: boolean
  warnings?: string[]
  liveStatus?: string
  failure?: FlowFailure | null
  themeVariant?: 'web' | 'hmi'
}>()

const effectiveStatus = computed(() => props.liveStatus || props.data?.status || 'pending')

const ICONS: Record<string, string> = {
  focklift: 'Sort',
  forkextend: 'Switch',
  head: 'RefreshRight',
  follow_back: 'Van',
  get_pallet: 'Aim',
  charge: 'Lightning',
  drive: 'Position',
  auto_drive: 'Location',
  wait: 'Timer'
}

const iconName = computed(() => ICONS[props.data.taskType] || 'Box')

const badge = computed(() => {
  const map: Record<string, string> = {
    pending: 'QUEUED',
    running: 'RUNNING',
    paused: 'PAUSED',
    succeeded: 'DONE',
    failed: 'FAILED',
    skipped: 'SKIPPED'
  }
  return map[effectiveStatus.value] || 'QUEUED'
})

const summary = computed(() => {
  const p = props.data.params || {}
  switch (props.data.taskType) {
    case 'focklift':
      return `pos=${p.pos ?? '?'}mm`
    case 'forkextend':
      return p.pos === 0 ? 'pos=0mm (收回)' : `pos=${p.pos ?? '?'}mm`
    case 'head':
      return `angle=${p.angle ?? '?'}°`
    case 'follow_back':
      return `${p.start_name ?? '?'}→${p.target_name ?? '?'}${p.get_pallet ? ' +取货' : ''}`
    case 'charge':
      return `goal=${p.goal || 'auto'}`
    case 'drive':
      return `${p.duration_s ?? '?'}s`
    case 'get_pallet':
      return '自动识别取货'
    case 'auto_drive':
      return `→${p.goal_name ?? '?'}`
    case 'wait':
      return p.time === -1 ? '等待确认' : `${p.time ?? '?'}s`
    default:
      return ''
  }
})

const failureTooltip = computed(() => {
  const f = props.failure
  if (!f) return ''
  const parts = [f.code ? `[${f.code}]` : '', f.title || '', f.detail || ''].filter(Boolean)
  if (f.suggestion) parts.push(`建议：${f.suggestion}`)
  return parts.join(' ')
})
</script>

<style scoped>
.task-node {
  position: relative;
  min-width: 176px;
  max-width: 220px;
  font-size: 12px;
}
.entry-pill {
  position: absolute;
  top: -11px;
  left: 8px;
  z-index: 4;
  background: #16a34a;
  color: #f0fdf4;
  font-size: 10px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 3px;
  letter-spacing: 0.04em;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.5);
}
.warn-pill {
  position: absolute;
  top: -9px;
  right: 8px;
  z-index: 4;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #f59e0b;
  color: #111827;
  font-size: 12px;
  font-weight: 900;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 0 8px rgba(245, 158, 11, 0.75);
  cursor: help;
}
.shell,
.inner {
  clip-path: polygon(0 0, calc(100% - 10px) 0, 100% 10px, 100% 100%, 10px 100%, 0 calc(100% - 10px));
}
.shell {
  background: #4b5563;
  padding: 1px;
}
.task-node.is-selected .shell {
  background: #b6ff3b;
  box-shadow: 0 0 0 1px rgba(182, 255, 59, 0.45);
}
.inner {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  background: rgba(8, 12, 9, 0.96);
}
.fail-bar {
  margin-top: 1px;
  padding: 3px 8px;
  background: rgba(127, 29, 29, 0.92);
  color: #fecaca;
  font-size: 10px;
  display: flex;
  align-items: center;
  gap: 4px;
  overflow: hidden;
}
.fail-code {
  font-family: Consolas, monospace;
  font-weight: 700;
  flex-shrink: 0;
}
.fail-msg {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.st-pending .shell {
  background: #4b5563;
}
.st-running .shell {
  background: #b6ff3b;
  box-shadow: 0 0 14px rgba(182, 255, 59, 0.65);
  animation: pulse 1.2s ease-in-out infinite;
}
.st-succeeded .shell {
  background: #7ee787;
}
.st-failed .shell {
  background: #ff4d4f;
}
.st-skipped .shell {
  background: #4b5563;
}
.st-paused .shell {
  background: #ffc53d;
}
@keyframes pulse {
  0%,
  100% {
    box-shadow: 0 0 8px rgba(182, 255, 59, 0.35);
  }
  50% {
    box-shadow: 0 0 18px rgba(182, 255, 59, 0.85);
  }
}
.icon {
  font-size: 18px;
  color: #b6ff3b;
  flex-shrink: 0;
}
.meta {
  flex: 1;
  min-width: 0;
}
.label {
  font-weight: 700;
  color: #e8f5e1;
}
.summary {
  color: #93a79a;
  font-size: 11px;
  font-family: Consolas, monospace;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.badge {
  font-family: Consolas, monospace;
  font-size: 9px;
  letter-spacing: 0.06em;
  color: #b6ff3b;
  flex-shrink: 0;
}

/* 车载屏 HMI 主题适配 */
.task-node.is-hmi {
  min-width: 192px;
  max-width: 240px;
  font-size: 13px;
}
.task-node.is-hmi .shell,
.task-node.is-hmi .inner {
  clip-path: none;
  border-radius: 12px;
}
.task-node.is-hmi .shell {
  background: var(--hmi-line-strong);
  padding: 2px;
  box-shadow: var(--hmi-shadow);
}
.task-node.is-hmi.is-selected .shell {
  background: var(--hmi-accent);
  box-shadow: 0 0 0 3px var(--hmi-accent-soft), var(--hmi-shadow);
}
.task-node.is-hmi .inner {
  padding: 10px 12px;
  background: var(--hmi-surface-2);
}
.task-node.is-hmi .icon {
  font-size: 19px;
  color: var(--hmi-accent);
}
.task-node.is-hmi .label {
  color: var(--hmi-text);
}
.task-node.is-hmi .summary {
  color: var(--hmi-muted);
  font-size: 12px;
}
.task-node.is-hmi .badge {
  color: var(--hmi-accent);
  font-size: 10px;
  font-weight: 700;
}
.task-node.is-hmi.st-pending .shell {
  background: var(--hmi-line-strong);
}
.task-node.is-hmi.st-running .shell {
  background: var(--hmi-accent);
  box-shadow: 0 0 0 3px var(--hmi-accent-glow);
}
.task-node.is-hmi.st-succeeded .shell {
  background: var(--hmi-ok);
}
.task-node.is-hmi.st-failed .shell {
  background: var(--hmi-danger);
}
.task-node.is-hmi.st-paused .shell {
  background: var(--hmi-warn);
}
.task-node.is-hmi .fail-bar {
  border-radius: 0 0 10px 10px;
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
}
</style>
