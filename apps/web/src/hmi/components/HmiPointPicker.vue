<template>
  <div class="points">
    <button
      v-for="name in names"
      :key="name"
      type="button"
      class="pt-btn"
      :class="{ on: name === modelValue }"
      @click="emit('update:modelValue', name)"
    >
      <HmiIcon name="pin" :size="18" class="pt-ico" />
      <span class="pt-name">{{ name }}</span>
      <HmiIcon v-if="name === modelValue" name="check" :size="16" class="pt-chk" />
    </button>
    <div v-if="!names.length" class="empty">
      <HmiIcon name="map" :size="24" />
      <span>当前地图没有可选点位</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useRobotStore } from '@/stores/robot'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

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
.points {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(138px, 1fr));
  gap: 10px;
}

.pt-btn {
  min-height: 64px;
  padding: 0 14px;
  border-radius: 16px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 18px;
  font-weight: 700;
  box-shadow: var(--hmi-chamfer);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  cursor: pointer;
  transition:
    transform 90ms ease,
    border-color 140ms ease,
    background-color 140ms ease;
}

.pt-btn:active {
  transform: scale(0.96);
}

.pt-ico {
  color: var(--hmi-muted);
}

.pt-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pt-btn.on {
  background: linear-gradient(135deg, var(--hmi-accent) 0%, var(--hmi-accent-2) 100%);
  border-color: transparent;
  color: var(--hmi-accent-text);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.24),
    0 6px 16px var(--hmi-accent-glow);
}

.pt-btn.on .pt-ico,
.pt-btn.on .pt-chk {
  color: currentColor;
}

.empty {
  grid-column: 1 / -1;
  min-height: 84px;
  border-radius: 16px;
  border: 1px dashed var(--hmi-line-strong);
  background: var(--hmi-surface-inset);
  color: var(--hmi-muted);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  font-size: 18px;
}
</style>
