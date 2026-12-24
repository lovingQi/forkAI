<template>
  <div class="tl-wrap" :class="{ large }">
    <div v-if="!steps.length" class="empty">无步骤明细记录</div>
    <template v-else>
      <!-- 耗时占比条 -->
      <div v-if="totalDur > 0 && steps.length > 1" class="ratio-bar" aria-label="步骤耗时占比">
        <div
          v-for="(s, idx) in steps"
          :key="`r-${s.id}-${idx}`"
          class="ratio-seg"
          :class="tone(s.status)"
          :style="{ width: `${Math.max(4, ratioOf(s))}%` }"
          :title="`${s.label}：${formatShortDur(s.durMs)}`"
        />
      </div>

      <!-- 步骤时间轴列表 -->
      <div class="rows">
        <div v-for="(s, idx) in steps" :key="`${s.id}-${idx}`" class="step-row" :class="tone(s.status)">
          <span class="idx">{{ idx + 1 }}</span>
          <span class="mark">{{ mark(s.status) }}</span>
          <div class="main">
            <div class="title-line">
              <span class="lbl">{{ s.label || s.call || s.id }}</span>
              <span v-if="s.type" class="type-tag">{{ s.type }}</span>
              <span v-if="s.errorCode" class="err-tag">{{ s.errorCode }}</span>
            </div>
            <div class="bar-track">
              <div class="bar-fill" :class="tone(s.status)" :style="{ width: `${barPct(s)}%` }" />
            </div>
          </div>
          <div class="right">
            <span class="dur">{{ s.durMs != null ? formatShortDur(s.durMs) : '-' }}</span>
            <span class="st">{{ statusText(s.status) }}</span>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { formatShortDur, type HistoryStep } from '@/api/history'

const props = withDefaults(
  defineProps<{
    steps: HistoryStep[]
    large?: boolean
  }>(),
  {
    large: false
  }
)

const totalDur = computed(() => props.steps.reduce((acc, s) => acc + Math.max(0, s.durMs || 0), 0))
const maxDur = computed(() => Math.max(1, ...props.steps.map((s) => Math.max(0, s.durMs || 0))))

function ratioOf(s: HistoryStep) {
  if (!totalDur.value || !s.durMs) return 0
  return (s.durMs / totalDur.value) * 100
}

function barPct(s: HistoryStep) {
  if (s.durMs == null) return 0
  if (s.durMs <= 0) return s.status === 'succeeded' ? 6 : 0
  return Math.max(8, Math.round((s.durMs / maxDur.value) * 100))
}

function tone(st: string) {
  if (st === 'succeeded' || st === 'done') return 'ok'
  if (st === 'failed') return 'danger'
  return 'muted'
}

function mark(st: string) {
  if (st === 'succeeded' || st === 'done') return '✓'
  if (st === 'failed') return '✕'
  return '·'
}

function statusText(st: string) {
  if (st === 'succeeded' || st === 'done') return '完成'
  if (st === 'failed') return '失败'
  if (st === 'cancelled') return '取消'
  return '跳过'
}
</script>

<style scoped>
.tl-wrap {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ratio-bar {
  height: 8px;
  border-radius: 999px;
  overflow: hidden;
  display: flex;
  gap: 2px;
  background: var(--hmi-surface-inset, rgba(148, 163, 184, 0.12));
}
.ratio-seg.ok { background: var(--hmi-ok, var(--hud-done, #10b981)); }
.ratio-seg.danger { background: var(--hmi-danger, var(--hud-danger, #ef4444)); }
.ratio-seg.muted { background: var(--hmi-muted, #64748b); opacity: 0.45; }

.rows {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.step-row {
  display: grid;
  grid-template-columns: 22px 20px 1fr auto;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 10px;
  border: 1px solid var(--hmi-line, var(--hud-line, rgba(148, 163, 184, 0.2)));
  background: var(--hmi-surface-2, rgba(0, 0, 0, 0.2));
}
.tl-wrap.large .step-row {
  padding: 10px 12px;
  font-size: 15px;
}
.idx {
  font-size: 12px;
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
  font-family: var(--hud-mono, monospace);
  text-align: center;
}
.mark {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 800;
}
.step-row.ok .mark {
  background: var(--hmi-ok-soft, rgba(16, 185, 129, 0.16));
  color: var(--hmi-ok, var(--hud-done, #10b981));
}
.step-row.danger .mark {
  background: var(--hmi-danger-soft, rgba(239, 68, 68, 0.16));
  color: var(--hmi-danger, var(--hud-danger, #ef4444));
}
.step-row.muted .mark {
  background: var(--hmi-surface-inset, rgba(148, 163, 184, 0.16));
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
}
.main {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.title-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.lbl {
  font-weight: 700;
  color: var(--hmi-text, var(--hud-text, #e8f5e1));
  word-break: break-word;
}
.type-tag {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
  font-family: var(--hud-mono, monospace);
  background: var(--hmi-surface-inset, rgba(148, 163, 184, 0.14));
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
}
.err-tag {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
  font-family: var(--hud-mono, monospace);
  background: var(--hmi-danger-soft, rgba(239, 68, 68, 0.16));
  color: var(--hmi-danger, var(--hud-danger, #ef4444));
  font-weight: 700;
}
.bar-track {
  height: 5px;
  border-radius: 999px;
  background: var(--hmi-surface-inset, rgba(148, 163, 184, 0.12));
  overflow: hidden;
}
.bar-fill {
  height: 100%;
  border-radius: 999px;
}
.bar-fill.ok { background: var(--hmi-ok, var(--hud-done, #10b981)); }
.bar-fill.danger { background: var(--hmi-danger, var(--hud-danger, #ef4444)); }
.bar-fill.muted { background: var(--hmi-muted, #64748b); opacity: 0.45; }
.right {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  font-variant-numeric: tabular-nums;
}
.dur {
  font-family: var(--hud-mono, monospace);
  font-size: 13px;
  font-weight: 700;
  color: var(--hmi-text, var(--hud-text, #e8f5e1));
}
.st {
  font-size: 11px;
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
}
.empty {
  font-size: 13px;
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
  padding: 6px 2px;
}
</style>
