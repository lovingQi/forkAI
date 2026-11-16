<template>
  <div class="steps">
    <span v-for="(step, i) in shown" :key="step.id || i" :class="{ on: step.status === 'running' || step.status === 'paused' }">
      {{ step.label }}
    </span>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ steps: Array<{ id?: string; label?: string; status?: string }> }>()
const shown = computed(() => {
  const list = props.steps || []
  if (list.length <= 6) return list
  const cur = Math.max(0, list.findIndex((s) => s.status === 'running' || s.status === 'paused'))
  return list.slice(Math.max(0, cur - 1), Math.max(0, cur - 1) + 5)
})
</script>

<style scoped>
.steps { display: flex; gap: 8px; flex-wrap: wrap; justify-content: center; }
.steps span {
  padding: 8px 12px;
  border-radius: 999px;
  background: var(--hmi-card);
  color: var(--hmi-muted);
  font-size: 16px;
}
.steps .on { background: var(--hmi-accent); color: var(--hmi-accent-text); }
</style>
