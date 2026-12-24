<template>
  <div class="chart-box">
    <div class="legend">
      <span class="lg"><i class="dot ok" />完成</span>
      <span class="lg"><i class="dot cancelled" />取消</span>
      <span class="lg"><i class="dot failed" />失败</span>
      <span v-if="showRateLine" class="lg"><i class="line-swatch" />成功率</span>
      <span v-if="hovered" class="tip">
        {{ hovered.label }}：共 {{ hovered.total }}（完成 {{ hovered.succeeded }} / 取消 {{ hovered.cancelled }} / 失败 {{ hovered.failed }}<template v-if="hovered.successRate != null"> · {{ hovered.successRate }}%</template>）
      </span>
      <span v-else-if="interactive" class="tip muted">点击柱子筛选对应时段</span>
    </div>

    <svg
      v-if="buckets.length"
      :viewBox="`0 0 ${W} ${H}`"
      class="svg"
      preserveAspectRatio="none"
      role="img"
      aria-label="任务趋势柱状图"
    >
      <!-- 水平网格线 -->
      <g v-for="g in gridLines" :key="g.y">
        <line :x1="PAD_L" :x2="W - PAD_R" :y1="g.y" :y2="g.y" class="grid-line" />
        <text :x="PAD_L - 6" :y="g.y + 4" text-anchor="end" class="axis-txt">{{ g.val }}</text>
      </g>

      <!-- 堆叠柱 -->
      <g
        v-for="(b, idx) in bars"
        :key="b.bucket.key"
        class="bar-col"
        :class="{ clickable: interactive && b.bucket.total > 0, active: activeKey === b.bucket.key }"
        @mouseenter="hovered = b.bucket"
        @mouseleave="hovered = null"
        @click="onBarClick(b.bucket)"
      >
        <rect :x="b.hitX" :y="PAD_T" :width="b.hitW" :height="plotH" class="hit-bg" />
        <rect
          v-if="b.hOk > 0"
          :x="b.x"
          :y="b.yOk"
          :width="b.w"
          :height="b.hOk"
          :rx="2"
          class="seg ok"
        />
        <rect
          v-if="b.hCancel > 0"
          :x="b.x"
          :y="b.yCancel"
          :width="b.w"
          :height="b.hCancel"
          :rx="2"
          class="seg cancelled"
        />
        <rect
          v-if="b.hFail > 0"
          :x="b.x"
          :y="b.yFail"
          :width="b.w"
          :height="b.hFail"
          :rx="2"
          class="seg failed"
        />
        <text
          v-if="b.bucket.total > 0 && buckets.length <= 12"
          :x="b.cx"
          :y="b.topY - 5"
          text-anchor="middle"
          class="top-num"
        >
          {{ b.bucket.total }}
        </text>
        <text
          v-if="showLabel(idx)"
          :x="b.cx"
          :y="H - 8"
          text-anchor="middle"
          class="axis-txt"
        >
          {{ b.bucket.shortLabel }}
        </text>
      </g>

      <!-- 周视图成功率折线 -->
      <polyline
        v-if="showRateLine && ratePoints.length >= 2"
        :points="rateLineStr"
        fill="none"
        class="rate-line"
      />
      <circle
        v-for="pt in showRateLine ? ratePoints : []"
        :key="pt.key"
        :cx="pt.x"
        :cy="pt.y"
        r="3.5"
        class="rate-dot"
      />
    </svg>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import type { HistoryBucket } from '@/api/history'

const props = withDefaults(
  defineProps<{
    buckets: HistoryBucket[]
    showRateLine?: boolean
    interactive?: boolean
    activeKey?: string | null
    height?: number
  }>(),
  {
    showRateLine: false,
    interactive: true,
    activeKey: null,
    height: 196
  }
)

const emit = defineEmits<{
  (e: 'select', bucket: HistoryBucket): void
}>()

const hovered = ref<HistoryBucket | null>(null)

const W = 680
const H = computed(() => props.height)
const PAD_L = 34
const PAD_R = 14
const PAD_T = 20
const PAD_B = 26
const plotW = W - PAD_L - PAD_R
const plotH = computed(() => H.value - PAD_T - PAD_B)

const maxVal = computed(() => {
  const m = Math.max(0, ...props.buckets.map((b) => b.total))
  if (m <= 4) return 4
  if (m <= 10) return Math.ceil(m / 2) * 2
  return Math.ceil(m / 5) * 5
})

const gridLines = computed(() => {
  const steps = 4
  const out = []
  for (let i = 0; i <= steps; i++) {
    const val = Math.round((maxVal.value / steps) * (steps - i))
    const y = PAD_T + (plotH.value / steps) * i
    out.push({ y, val })
  }
  return out
})

const bars = computed(() => {
  const n = props.buckets.length || 1
  const slotW = plotW / n
  const barW = Math.max(6, Math.min(34, slotW * 0.58))
  const baseY = PAD_T + plotH.value
  return props.buckets.map((bucket, idx) => {
    const cx = PAD_L + slotW * idx + slotW / 2
    const x = cx - barW / 2
    const scale = plotH.value / maxVal.value
    const hOk = bucket.succeeded * scale
    const hCancel = bucket.cancelled * scale
    const hFail = bucket.failed * scale
    const yOk = baseY - hOk
    const yCancel = yOk - hCancel
    const yFail = yCancel - hFail
    const topY = Math.min(yOk, yCancel, yFail)
    return {
      bucket,
      cx,
      x,
      w: barW,
      hitX: PAD_L + slotW * idx,
      hitW: slotW,
      hOk,
      hCancel,
      hFail,
      yOk,
      yCancel,
      yFail,
      topY
    }
  })
})

const ratePoints = computed(() => {
  return bars.value
    .filter((b) => b.bucket.successRate != null)
    .map((b) => ({
      key: b.bucket.key,
      x: b.cx,
      y: PAD_T + plotH.value * (1 - (b.bucket.successRate || 0) / 100)
    }))
})

const rateLineStr = computed(() => ratePoints.value.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' '))

function showLabel(idx: number) {
  const n = props.buckets.length
  if (n <= 10) return true
  if (n === 24) return idx % 3 === 0 || idx === 23
  return idx % 5 === 0 || idx === n - 1
}

function onBarClick(bucket: HistoryBucket) {
  if (!props.interactive || bucket.total <= 0) return
  emit('select', bucket)
}
</script>

<style scoped>
.chart-box {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}
.legend {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
}
.lg {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.dot {
  width: 9px;
  height: 9px;
  border-radius: 2px;
  display: inline-block;
}
.dot.ok { background: var(--hmi-ok, var(--hud-done, #10b981)); }
.dot.cancelled { background: var(--hmi-muted, #64748b); opacity: 0.65; }
.dot.failed { background: var(--hmi-danger, var(--hud-danger, #ef4444)); }
.line-swatch {
  width: 14px;
  height: 2px;
  background: var(--hmi-accent, var(--hud-accent, #3b82f6));
  display: inline-block;
}
.tip {
  margin-left: auto;
  color: var(--hmi-text, var(--hud-text, #e8f5e1));
  font-variant-numeric: tabular-nums;
}
.tip.muted {
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
}
.svg {
  width: 100%;
  height: auto;
  display: block;
}
.grid-line {
  stroke: var(--hmi-line, var(--hud-line, rgba(148, 163, 184, 0.2)));
  stroke-dasharray: 3 3;
}
.axis-txt {
  fill: var(--hmi-muted, var(--hud-muted, #7f8f84));
  font-size: 11px;
  font-family: var(--hud-mono, monospace);
}
.top-num {
  fill: var(--hmi-text-2, var(--hud-text, #e8f5e1));
  font-size: 11px;
  font-weight: 700;
  font-family: var(--hud-mono, monospace);
}
.hit-bg {
  fill: transparent;
  transition: fill 0.15s ease;
}
.bar-col.clickable {
  cursor: pointer;
}
.bar-col.clickable:hover .hit-bg,
.bar-col.active .hit-bg {
  fill: var(--hmi-accent-soft, rgba(182, 255, 59, 0.08));
}
.seg.ok { fill: var(--hmi-ok, var(--hud-done, #10b981)); }
.seg.cancelled { fill: var(--hmi-muted, #64748b); opacity: 0.55; }
.seg.failed { fill: var(--hmi-danger, var(--hud-danger, #ef4444)); }
.rate-line {
  stroke: var(--hmi-accent, var(--hud-accent, #3b82f6));
  stroke-width: 2;
  stroke-linejoin: round;
}
.rate-dot {
  fill: var(--hmi-surface-2, var(--hud-bg, #050806));
  stroke: var(--hmi-accent, var(--hud-accent, #3b82f6));
  stroke-width: 2;
}
</style>
