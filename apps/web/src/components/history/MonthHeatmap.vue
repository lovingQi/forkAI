<template>
  <div class="hm-wrap">
    <div class="hm-head">
      <span v-for="w in weekdays" :key="w" class="hm-wd">{{ w }}</span>
    </div>
    <div class="hm-grid">
      <span v-for="n in leadingBlanks" :key="`b-${n}`" class="hm-blank" />
      <button
        v-for="b in buckets"
        :key="b.key"
        type="button"
        class="hm-cell"
        :class="[levelClass(b.total), { hasData: b.total > 0, active: activeDate === b.date }]"
        :title="`${b.date}：共 ${b.total} 次（完成 ${b.succeeded} / 失败 ${b.failed} / 取消 ${b.cancelled}）`"
        @click="onPick(b)"
      >
        <span class="day-num">{{ b.shortLabel }}</span>
        <span v-if="b.total > 0" class="cnt">{{ b.total }}</span>
        <i v-if="b.failed > 0" class="fail-dot" aria-label="含失败任务" />
      </button>
    </div>
    <div class="hm-foot">
      <span>少</span>
      <i class="sw l0" /><i class="sw l1" /><i class="sw l2" /><i class="sw l3" /><i class="sw l4" />
      <span>多</span>
      <span class="sep">·</span>
      <i class="fail-swatch" />
      <span>含失败任务（点击日期可下钻）</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { HistoryBucket } from '@/api/history'

const props = defineProps<{
  buckets: HistoryBucket[]
  activeDate?: string | null
}>()

const emit = defineEmits<{
  (e: 'select', bucket: HistoryBucket): void
}>()

const weekdays = ['一', '二', '三', '四', '五', '六', '日']

const leadingBlanks = computed(() => {
  const first = props.buckets[0]
  if (!first) return 0
  return typeof first.weekday === 'number' ? first.weekday : 0
})

const maxTotal = computed(() => Math.max(1, ...props.buckets.map((b) => b.total)))

function levelClass(total: number) {
  if (total <= 0) return 'l0'
  const r = total / maxTotal.value
  if (r <= 0.25) return 'l1'
  if (r <= 0.5) return 'l2'
  if (r <= 0.75) return 'l3'
  return 'l4'
}

function onPick(b: HistoryBucket) {
  if (b.total <= 0) return
  emit('select', b)
}
</script>

<style scoped>
.hm-wrap {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.hm-head,
.hm-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 6px;
}
.hm-wd {
  text-align: center;
  font-size: 11px;
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
}
.hm-blank {
  min-height: 44px;
}
.hm-cell {
  position: relative;
  min-height: 44px;
  border-radius: 6px;
  border: 1px solid var(--hmi-line, var(--hud-line, rgba(148, 163, 184, 0.22)));
  background: transparent;
  color: var(--hmi-text, var(--hud-text, #e8f5e1));
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  padding: 4px;
  font-family: var(--hud-mono, monospace);
}
.hm-cell.hasData {
  cursor: pointer;
}
.hm-cell.hasData:hover,
.hm-cell.active {
  border-color: var(--hmi-accent, var(--hud-accent, #b6ff3b));
}
.hm-cell.l0 { opacity: 0.45; }
.hm-cell.l1 { background: rgba(16, 185, 129, 0.14); }
.hm-cell.l2 { background: rgba(16, 185, 129, 0.26); }
.hm-cell.l3 { background: rgba(16, 185, 129, 0.42); }
.hm-cell.l4 { background: rgba(16, 185, 129, 0.62); }
.day-num {
  font-size: 11px;
  color: var(--hmi-muted, var(--hud-muted, #94a3b8));
}
.hm-cell.hasData .day-num {
  color: var(--hmi-text, var(--hud-text, #e8f5e1));
}
.cnt {
  font-size: 13px;
  font-weight: 800;
}
.fail-dot {
  position: absolute;
  top: 4px;
  right: 4px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--hmi-danger, var(--hud-danger, #ff4d4f));
}
.hm-foot {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
}
.sw {
  width: 12px;
  height: 12px;
  border-radius: 3px;
  border: 1px solid var(--hmi-line, var(--hud-line, rgba(148, 163, 184, 0.22)));
  display: inline-block;
}
.sw.l1 { background: rgba(16, 185, 129, 0.16); }
.sw.l2 { background: rgba(16, 185, 129, 0.30); }
.sw.l3 { background: rgba(16, 185, 129, 0.48); }
.sw.l4 { background: rgba(16, 185, 129, 0.68); }
.fail-swatch {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--hmi-danger, var(--hud-danger, #ff4d4f));
  display: inline-block;
}
.sep { opacity: 0.5; }
</style>
