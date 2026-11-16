<template>
  <div class="points">
    <button
      v-for="name in names"
      :key="name"
      type="button"
      class="hmi-btn"
      :class="{ on: name === modelValue }"
      @click="emit('update:modelValue', name)"
    >
      {{ name }}
    </button>
    <p v-if="!names.length">当前地图没有点位</p>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRobotStore } from '@/stores/robot'

defineProps<{ modelValue: string }>()
const emit = defineEmits<{ 'update:modelValue': [string] }>()
const robot = useRobotStore()

const names = computed(() => {
  const list = robot.map?.data?.Objs?.PathPoint
  const found = Array.isArray(list) ? list.map((p: any) => String(p?.name || '')).filter(Boolean) : []
  return [...new Set(found)].sort((a, b) => a.localeCompare(b, 'zh', { numeric: true }))
})
</script>

<style scoped>
.points { display: flex; flex-wrap: wrap; gap: 12px; }
.points .on { background: var(--hmi-accent); color: var(--hmi-accent-text); }
</style>
