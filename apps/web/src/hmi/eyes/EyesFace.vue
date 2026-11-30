<template>
  <svg data-testid="hmi-eyes" viewBox="0 0 720 360" class="eyes" :class="`mood-${pose.mood}`">
    <defs>
      <radialGradient id="eye-aura" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="var(--eye-aura-color)" stop-opacity="0.46" />
        <stop offset="56%" stop-color="var(--eye-aura-color)" stop-opacity="0.12" />
        <stop offset="100%" stop-color="var(--eye-aura-color)" stop-opacity="0" />
      </radialGradient>

      <linearGradient id="eye-sclera" x1="0%" y1="0%" x2="0%" y2="100%">
        <stop offset="0%" stop-color="var(--eye-fill-top)" />
        <stop offset="100%" stop-color="var(--eye-fill-bot)" />
      </linearGradient>

      <clipPath v-for="(eye, idx) in eyes" :id="`eye-clip-${idx}`" :key="`clip-${idx}`">
        <path :d="aperturePath(eye.cx, eye.side)" />
      </clipPath>
    </defs>

    <g v-for="(eye, idx) in eyes" :key="eye.cx">
      <!-- 柔和氛围光晕 -->
      <ellipse :cx="eye.cx" :cy="CY" :rx="138 * pose.scale" :ry="124 * pose.scale" fill="url(#eye-aura)" />

      <!-- 曲线动态眼睑裁剪后的数字眼眸 -->
      <g :clip-path="`url(#eye-clip-${idx})`">
        <rect
          :x="eye.cx - rx"
          :y="CY - ry"
          :width="rx * 2"
          :height="ry * 2"
          :rx="rx * 0.72"
          :ry="ry * 0.72"
          fill="url(#eye-sclera)"
        />
        <!-- 瞳孔 -->
        <ellipse
          :cx="eye.cx + pose.lookX * 28"
          :cy="CY + pose.lookY * 20"
          :rx="pupilRx"
          :ry="pupilRy"
          fill="var(--hmi-pupil)"
          opacity="0.94"
        />
        <!-- 主高光点 + 次高光点（坐落于瞳孔上沿，带轻微视差） -->
        <ellipse
          :cx="eye.cx - 12 + pose.lookX * 22"
          :cy="CY - 16 + pose.lookY * 16"
          rx="14"
          ry="10"
          fill="#ffffff"
          opacity="0.92"
          :transform="`rotate(-24 ${eye.cx - 12 + pose.lookX * 22} ${CY - 16 + pose.lookY * 16})`"
        />
        <circle
          :cx="eye.cx + 15 + pose.lookX * 24"
          :cy="CY + 16 + pose.lookY * 18"
          r="5.5"
          fill="#ffffff"
          opacity="0.62"
        />
      </g>

      <!-- 轻盈悬浮眉弧 -->
      <path
        :d="browPath(eye.cx, eye.side)"
        fill="none"
        stroke="var(--eye-fill-top)"
        stroke-width="7.5"
        stroke-linecap="round"
        opacity="0.86"
      />
    </g>
  </svg>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import type { EyePose } from './eyesEngine'

const props = defineProps<{ pose: EyePose }>()

const CY = 192
const eyes = [
  { cx: 214, side: -1 },
  { cx: 506, side: 1 }
] as const

const rx = computed(() => 84 * props.pose.scale)
const ry = computed(() => 78 * props.pose.scale)
const pupilRx = computed(() => (props.pose.mood === 'listening' ? 35 : 30))
const pupilRy = computed(() => (props.pose.mood === 'listening' ? 40 : 35))

function aperturePath(cx: number, side: number): string {
  const w = rx.value + 12
  const h = ry.value + 16
  const topBase = CY - h
  const botBase = CY + h
  const span = ry.value * 2 + 12

  const lid = Math.max(0, Math.min(0.98, props.pose.lid))
  const lower = Math.max(0, Math.min(0.45, props.pose.lowerLid))
  const sadTilt = props.pose.mood === 'sad' ? 20 : 0

  // lid=0 时上沿完全在眼眶之上，保证圆润轮廓不被平切
  const topDrop = lid * span * 0.96
  const topLeft = topBase + topDrop + (side === -1 ? sadTilt : 0)
  const topRight = topBase + topDrop + (side === 1 ? sadTilt : 0)
  const topMidY = (topLeft + topRight) / 2 - (1 - lid) * 18 + lid * 14

  const botRise = lower * span * 0.85
  const botY = botBase - botRise
  const botMidY = botY + (1 - lower * 2.2) * 18 - lower * 44

  const clampedTopMid = Math.min(topMidY, botMidY - 2)
  const clampedTopL = Math.min(topLeft, botY - 2)
  const clampedTopR = Math.min(topRight, botY - 2)

  return [
    `M ${cx - w} ${clampedTopL.toFixed(1)}`,
    `Q ${cx} ${clampedTopMid.toFixed(1)} ${cx + w} ${clampedTopR.toFixed(1)}`,
    `L ${cx + w} ${botY.toFixed(1)}`,
    `Q ${cx} ${botMidY.toFixed(1)} ${cx - w} ${botY.toFixed(1)}`,
    'Z'
  ].join(' ')
}

function browPath(cx: number, side: number): string {
  const b = props.pose.brow
  const liftY = props.pose.lookY * 6 - b * 12
  const base = CY - ry.value - 26 + liftY
  const sadOuterDrop = props.pose.mood === 'sad' ? 16 : 0
  const yL = base + (side === -1 ? sadOuterDrop : 0)
  const yR = base + (side === 1 ? sadOuterDrop : 0)
  const ctrlY = (yL + yR) / 2 - 14 - b * 12
  return `M ${cx - 54} ${yL.toFixed(1)} Q ${cx} ${ctrlY.toFixed(1)} ${cx + 54} ${yR.toFixed(1)}`
}
</script>

<style scoped>
.eyes {
  width: min(820px, 86%);
  height: auto;
  --eye-fill-top: var(--hmi-eye);
  --eye-fill-bot: var(--hmi-eye-2, var(--hmi-eye));
  --eye-aura-color: var(--hmi-eye-glow, var(--hmi-accent));
  transition: filter 240ms ease;
}

.eyes.mood-listening {
  --eye-aura-color: var(--hmi-accent-2, var(--hmi-accent));
}

.eyes.mood-sleepy {
  --eye-aura-color: var(--hmi-warn);
}

.eyes.mood-sad {
  --eye-aura-color: var(--hmi-danger);
}
</style>
