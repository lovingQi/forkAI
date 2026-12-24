<template>
  <div class="donut-wrap" :class="{ compact }">
    <div v-if="items.length" class="donut-body">
      <div class="svg-holder" :style="{ width: `${size}px`, height: `${size}px` }">
        <svg :viewBox="`0 0 ${size} ${size}`" class="donut-svg" role="img" aria-label="任务分类占比">
          <circle
            class="track"
            :cx="center"
            :cy="center"
            :r="radius"
            :stroke-width="stroke"
            fill="none"
          />
          <circle
            v-for="seg in segments"
            :key="seg.item.key"
            class="seg"
            :class="{ clickable: interactive, active: activeKey === seg.item.key }"
            :cx="center"
            :cy="center"
            :r="radius"
            :stroke="seg.color"
            :stroke-width="activeKey === seg.item.key ? stroke + 3 : stroke"
            fill="none"
            :stroke-dasharray="`${seg.dash} ${circumference}`"
            :stroke-dashoffset="seg.offset"
            :transform="`rotate(-90 ${center} ${center})`"
            @click="onPick(seg.item)"
          />
        </svg>
        <div class="center-txt">
          <strong>{{ totalCount }}</strong>
          <span>总任务</span>
        </div>
      </div>

      <div class="legend-list">
        <button
          v-for="item in items"
          :key="item.key"
          type="button"
          class="leg-row"
          :class="{ clickable: interactive, active: activeKey === item.key }"
          @click="onPick(item)"
        >
          <span class="leg-left">
            <i class="sw" :style="{ background: colorOf(item.key) }" />
            <span class="name">{{ item.label }}</span>
          </span>
          <span class="leg-right">
            <strong class="cnt">{{ item.total }}</strong>
            <span class="pct">{{ item.ratio }}%</span>
            <span class="sr" :class="srTone(item.successRate)">成 {{ item.successRate }}%</span>
          </span>
        </button>
      </div>
    </div>

    <div v-else class="empty">当前周期暂无任务分类数据</div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { CATEGORY_COLORS, type HistoryCategoryStat } from '@/api/history'

const props = withDefaults(
  defineProps<{
    items: HistoryCategoryStat[]
    size?: number
    stroke?: number
    interactive?: boolean
    activeKey?: string | null
    compact?: boolean
  }>(),
  {
    size: 132,
    stroke: 16,
    interactive: true,
    activeKey: null,
    compact: false
  }
)

const emit = defineEmits<{
  (e: 'select', item: HistoryCategoryStat): void
}>()

const totalCount = computed(() => props.items.reduce((s, it) => s + it.total, 0))
const center = computed(() => props.size / 2)
const radius = computed(() => (props.size - props.stroke) / 2 - 3)
const circumference = computed(() => 2 * Math.PI * radius.value)

function colorOf(key: string) {
  return CATEGORY_COLORS[key] || '#64748b'
}

const segments = computed(() => {
  const tot = totalCount.value || 1
  let acc = 0
  return props.items.map((item) => {
    const frac = item.total / tot
    const dash = Math.max(0, frac * circumference.value - 1.5)
    const offset = -acc * circumference.value
    acc += frac
    return {
      item,
      color: colorOf(item.key),
      dash,
      offset
    }
  })
})

function srTone(rate: number) {
  if (rate >= 90) return 'ok'
  if (rate >= 70) return 'warn'
  return 'danger'
}

function onPick(item: HistoryCategoryStat) {
  if (!props.interactive) return
  emit('select', item)
}
</script>

<style scoped>
.donut-wrap {
  width: 100%;
}
.donut-body {
  display: flex;
  align-items: center;
  gap: 18px;
}
.donut-wrap.compact .donut-body {
  gap: 14px;
}
.svg-holder {
  position: relative;
  flex-shrink: 0;
}
.donut-svg {
  width: 100%;
  height: 100%;
  display: block;
}
.track {
  stroke: var(--hmi-line, var(--hud-line, rgba(148, 163, 184, 0.2)));
}
.seg {
  transition: stroke-width 0.15s ease, opacity 0.15s ease;
}
.seg.clickable {
  cursor: pointer;
}
.center-txt {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  pointer-events: none;
}
.center-txt strong {
  font-size: 22px;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  color: var(--hmi-text, var(--hud-text, #e8f5e1));
}
.center-txt span {
  font-size: 11px;
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
}
.legend-list {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.leg-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 6px 10px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: var(--hmi-surface-1, rgba(255, 255, 255, 0.03));
  color: var(--hmi-text, var(--hud-text, #e8f5e1));
  font-size: 13px;
  text-align: left;
}
.leg-row.clickable {
  cursor: pointer;
}
.leg-row.clickable:hover,
.leg-row.active {
  border-color: var(--hmi-accent, var(--hud-accent, #3b82f6));
}
.leg-left,
.leg-right {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-variant-numeric: tabular-nums;
}
.sw {
  width: 10px;
  height: 10px;
  border-radius: 3px;
  flex-shrink: 0;
}
.name {
  font-weight: 600;
}
.cnt {
  font-weight: 800;
}
.pct {
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
  min-width: 40px;
  text-align: right;
}
.sr {
  font-size: 12px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 999px;
}
.sr.ok { color: var(--hmi-ok, var(--hud-done, #10b981)); background: var(--hmi-ok-soft, rgba(16, 185, 129, 0.14)); }
.sr.warn { color: var(--hmi-warn, var(--hud-warn, #f59e0b)); background: var(--hmi-warn-soft, rgba(245, 158, 11, 0.14)); }
.sr.danger { color: var(--hmi-danger, var(--hud-danger, #ef4444)); background: var(--hmi-danger-soft, rgba(239, 68, 68, 0.14)); }
.empty {
  padding: 18px 8px;
  text-align: center;
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
  font-size: 13px;
}
@media (max-width: 640px) {
  .donut-body {
    flex-direction: column;
    align-items: stretch;
  }
  .svg-holder {
    margin: 0 auto;
  }
}
</style>
