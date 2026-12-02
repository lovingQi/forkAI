<template>
  <div class="fork-gauge" :class="mode" aria-hidden="true">
    <svg class="mast-svg" :viewBox="mode === 'detail' ? '0 0 116 84' : '0 0 64 56'">
      <!-- 垂直门架导轨与刻度 -->
      <rect x="10" y="6" width="8" :height="trackH" rx="3" class="rail-bg" />
      <rect x="11.5" :y="fillY" width="5" :height="fillH" rx="2.5" class="rail-fill" />

      <!-- 毫米刻度线 -->
      <g class="ticks">
        <line x1="21" :y1="topY" x2="29" :y2="topY" />
        <line x1="21" :y1="midY" x2="26" :y2="midY" />
        <line x1="21" :y1="botY" x2="29" :y2="botY" />
      </g>

      <!-- 目标高度虚线参考标（仅详细模式且目标与当前不同时） -->
      <g v-if="mode === 'detail' && showTarget" :transform="`translate(0, ${targetY.toFixed(1)})`" class="ghost-fork">
        <line x1="8" y1="0" x2="72" y2="0" stroke-dasharray="3 3" />
        <text x="76" y="4" class="tick-txt target">{{ target }}mm</text>
      </g>

      <!-- 实时可动小货叉滑块 -->
      <g :transform="`translate(0, ${carriageY.toFixed(1)})`" class="carriage">
        <rect x="7" y="-5" width="14" height="10" rx="2.5" class="carriage-body" />
        <path :d="mode === 'detail' ? 'M 21 2 H 68 L 65 5 H 21 Z' : 'M 21 2 H 56 L 53 5 H 21 Z'" class="fork-blade" />
        <circle cx="14" cy="0" r="2" class="carriage-pin" />
      </g>

      <!-- 详细模式上下限刻度文字 -->
      <template v-if="mode === 'detail'">
        <text x="33" :y="topY + 3.5" class="tick-txt">{{ max }}</text>
        <text x="33" :y="botY + 3.5" class="tick-txt">{{ min }}</text>
      </template>
    </svg>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    height: number | null
    min?: number
    max?: number
    target?: number | null
    mode?: 'compact' | 'detail'
  }>(),
  {
    min: 75,
    max: 210,
    target: null,
    mode: 'compact'
  }
)

const topY = 10
const botY = computed(() => (props.mode === 'detail' ? 74 : 46))
const midY = computed(() => (topY + botY.value) / 2)
const trackH = computed(() => botY.value - topY + 8)

function ratioOf(val: number | null | undefined) {
  if (val == null || Number.isNaN(val)) return 0
  const span = Math.max(1, props.max - props.min)
  return Math.max(0, Math.min(1, (val - props.min) / span))
}

const curRatio = computed(() => ratioOf(props.height))
const carriageY = computed(() => botY.value - curRatio.value * (botY.value - topY))
const fillY = computed(() => carriageY.value)
const fillH = computed(() => Math.max(3, botY.value - carriageY.value + 4))

const showTarget = computed(() => props.target != null && props.height != null && Math.abs(props.target - props.height) >= 5)
const targetY = computed(() => botY.value - ratioOf(props.target) * (botY.value - topY))
</script>

<style scoped>
.fork-gauge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.fork-gauge.compact .mast-svg {
  width: 58px;
  height: 50px;
}

.fork-gauge.detail .mast-svg {
  width: 112px;
  height: 78px;
}

.rail-bg {
  fill: var(--hmi-surface-inset);
  stroke: var(--hmi-line-strong);
  stroke-width: 1;
}

.rail-fill {
  fill: var(--hmi-accent);
  opacity: 0.72;
  transition: y 260ms cubic-bezier(0.2, 0.8, 0.2, 1), height 260ms cubic-bezier(0.2, 0.8, 0.2, 1);
}

.ticks line {
  stroke: var(--hmi-muted);
  stroke-width: 1.3;
  stroke-linecap: round;
  opacity: 0.55;
}

.carriage {
  transition: transform 280ms cubic-bezier(0.2, 0.8, 0.2, 1);
}

.carriage-body {
  fill: var(--hmi-accent);
}

.carriage-pin {
  fill: var(--hmi-surface-2);
}

.fork-blade {
  fill: var(--hmi-text-2);
}

.ghost-fork line {
  stroke: var(--hmi-warn);
  stroke-width: 1.6;
}

.tick-txt {
  font-size: 10px;
  font-weight: 700;
  fill: var(--hmi-muted);
  font-family: 'JetBrains Mono', Consolas, monospace;
}

.tick-txt.target {
  fill: var(--hmi-warn);
}
</style>
