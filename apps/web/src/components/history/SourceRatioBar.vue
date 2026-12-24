<template>
  <div class="src-wrap">
    <div v-if="items.length" class="bar" role="img" aria-label="任务来源占比">
      <button
        v-for="item in items"
        :key="item.key"
        type="button"
        class="seg"
        :style="{ width: `${Math.max(4, item.ratio)}%`, background: colorOf(item.key) }"
        :title="`${item.label}：${item.total} 次（${item.ratio}%）`"
        @click="interactive && emit('select', item)"
      />
    </div>
    <div v-else class="bar empty-bar" />

    <div v-if="items.length" class="chips">
      <button
        v-for="item in items"
        :key="item.key"
        type="button"
        class="chip"
        :class="{ clickable: interactive, active: activeKey === item.key }"
        @click="interactive && emit('select', item)"
      >
        <i class="dot" :style="{ background: colorOf(item.key) }" />
        <span>{{ item.label }}</span>
        <strong>{{ item.total }}</strong>
        <span class="pct">{{ item.ratio }}%</span>
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { SOURCE_COLORS, type HistorySourceStat } from '@/api/history'

withDefaults(
  defineProps<{
    items: HistorySourceStat[]
    interactive?: boolean
    activeKey?: string | null
  }>(),
  {
    interactive: true,
    activeKey: null
  }
)

const emit = defineEmits<{
  (e: 'select', item: HistorySourceStat): void
}>()

function colorOf(key: string) {
  return SOURCE_COLORS[key] || '#64748b'
}
</script>

<style scoped>
.src-wrap {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.bar {
  height: 12px;
  border-radius: 999px;
  overflow: hidden;
  display: flex;
  gap: 2px;
  background: var(--hmi-surface-inset, rgba(148, 163, 184, 0.14));
}
.empty-bar {
  opacity: 0.5;
}
.seg {
  height: 100%;
  border: 0;
  padding: 0;
  cursor: pointer;
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--hmi-line, var(--hud-line, rgba(148, 163, 184, 0.24)));
  background: var(--hmi-surface-1, rgba(255, 255, 255, 0.03));
  color: var(--hmi-text, var(--hud-text, #e8f5e1));
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}
.chip.clickable {
  cursor: pointer;
}
.chip.clickable:hover,
.chip.active {
  border-color: var(--hmi-accent, var(--hud-accent, #3b82f6));
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.pct {
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
}
</style>
