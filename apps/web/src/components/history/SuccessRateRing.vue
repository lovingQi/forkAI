<template>
  <div class="ring-wrap" :style="{ width: `${size}px`, height: `${size}px` }">
    <svg :viewBox="`0 0 ${size} ${size}`" class="ring-svg" aria-hidden="true">
      <circle
        class="track"
        :cx="center"
        :cy="center"
        :r="radius"
        :stroke-width="stroke"
        fill="none"
      />
      <circle
        class="arc"
        :class="tone"
        :cx="center"
        :cy="center"
        :r="radius"
        :stroke-width="stroke"
        fill="none"
        stroke-linecap="round"
        :stroke-dasharray="circumference"
        :stroke-dashoffset="dashOffset"
        :transform="`rotate(-90 ${center} ${center})`"
      />
    </svg>
    <div class="ring-label">
      <strong class="val" :class="tone">{{ hasData ? `${rateText}%` : '--' }}</strong>
      <span v-if="subtitle" class="sub">{{ subtitle }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    rate: number
    total?: number
    size?: number
    stroke?: number
    subtitle?: string
  }>(),
  {
    total: 0,
    size: 112,
    stroke: 10,
    subtitle: '成功率'
  }
)

const hasData = computed(() => (props.total ?? 0) > 0)
const clamped = computed(() => Math.max(0, Math.min(100, Number(props.rate) || 0)))
const rateText = computed(() => (Number.isInteger(clamped.value) ? String(clamped.value) : clamped.value.toFixed(1)))
const center = computed(() => props.size / 2)
const radius = computed(() => (props.size - props.stroke) / 2 - 2)
const circumference = computed(() => 2 * Math.PI * radius.value)
const dashOffset = computed(() => {
  if (!hasData.value) return circumference.value
  return circumference.value * (1 - clamped.value / 100)
})
const tone = computed(() => {
  if (!hasData.value) return 'muted'
  if (clamped.value >= 90) return 'ok'
  if (clamped.value >= 70) return 'warn'
  return 'danger'
})
</script>

<style scoped>
.ring-wrap {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.ring-svg {
  width: 100%;
  height: 100%;
  display: block;
}
.track {
  stroke: var(--hmi-line-strong, var(--hud-line, rgba(148, 163, 184, 0.25)));
}
.arc {
  transition: stroke-dashoffset 0.35s ease;
}
.arc.ok { stroke: var(--hmi-ok, var(--hud-done, #10b981)); }
.arc.warn { stroke: var(--hmi-warn, var(--hud-warn, #f59e0b)); }
.arc.danger { stroke: var(--hmi-danger, var(--hud-danger, #ef4444)); }
.arc.muted { stroke: var(--hmi-muted, var(--hud-muted, #64748b)); }

.ring-label {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  line-height: 1.15;
}
.val {
  font-size: 20px;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
}
.val.ok { color: var(--hmi-ok, var(--hud-done, #10b981)); }
.val.warn { color: var(--hmi-warn, var(--hud-warn, #f59e0b)); }
.val.danger { color: var(--hmi-danger, var(--hud-danger, #ef4444)); }
.val.muted { color: var(--hmi-muted, var(--hud-muted, #64748b)); }
.sub {
  font-size: 11px;
  color: var(--hmi-muted, var(--hud-muted, #7f8f84));
  margin-top: 2px;
}
</style>
