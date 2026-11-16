<template>
  <svg data-testid="hmi-eyes" viewBox="0 0 640 300" class="eyes">
    <g v-for="cx in [180, 460]" :key="cx">
      <ellipse :cx="cx" :cy="150" :rx="78 * pose.scale" :ry="64 * pose.scale" fill="var(--hmi-eye)" />
      <ellipse
        :cx="cx + pose.lookX * 26"
        :cy="150 + pose.lookY * 18"
        rx="22"
        ry="26"
        fill="var(--hmi-pupil)"
      />
      <rect
        :x="cx - 90"
        y="70"
        width="180"
        :height="20 + pose.lid * 90"
        fill="var(--hmi-bg)"
      />
      <path
        :d="`M ${cx - 70} ${108 + pose.brow * 16} Q ${cx} ${88 + pose.brow * 28} ${cx + 70} ${108 + pose.brow * 16}`"
        fill="none"
        stroke="var(--hmi-eye)"
        stroke-width="8"
        stroke-linecap="round"
      />
    </g>
  </svg>
</template>

<script setup lang="ts">
import type { EyePose } from './eyesEngine'

defineProps<{ pose: EyePose }>()
</script>

<style scoped>
.eyes { width: min(720px, 90%); height: auto; }
</style>
