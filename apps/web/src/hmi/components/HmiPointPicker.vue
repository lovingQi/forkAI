<template>
  <div class="picker">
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

      <button
        v-if="names.length && !hideMapToggle"
        type="button"
        class="map-toggle"
        :class="{ active: mapOpen }"
        @click="mapOpen = !mapOpen"
      >
        <HmiIcon name="map" :size="18" />
        <span>{{ mapOpen ? '收起地图' : '地图选点' }}</span>
      </button>

      <div v-if="!names.length" class="empty">
        <HmiIcon name="map" :size="24" />
        <span>当前地图没有可选点位</span>
      </div>
    </div>

    <HmiMiniMap
      v-if="names.length && mapOpen"
      :selected="modelValue"
      @select="emit('update:modelValue', $event)"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRobotStore } from '@/stores/robot'
import HmiIcon from '@/hmi/components/HmiIcon.vue'
import HmiMiniMap from '@/hmi/components/HmiMiniMap.vue'

const props = withDefaults(
  defineProps<{
    modelValue: string
    defaultMapOpen?: boolean
    hideMapToggle?: boolean
  }>(),
  {
    defaultMapOpen: false,
    hideMapToggle: false
  }
)
const emit = defineEmits<{ 'update:modelValue': [string] }>()
const robot = useRobotStore()
const mapOpen = ref(props.defaultMapOpen)

const names = computed(() => {
  const list = robot.map?.data?.Objs?.PathPoint
  const found = Array.isArray(list) ? list.map((p: any) => String(p?.name || '')).filter(Boolean) : []
  return [...new Set(found)].sort((a, b) => a.localeCompare(b, 'zh', { numeric: true }))
})
</script>

<style scoped>
.picker {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.points {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(134px, 1fr));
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

.pt-btn:active,
.map-toggle:active {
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

.map-toggle {
  min-height: 64px;
  padding: 0 14px;
  border-radius: 16px;
  border: 1px dashed var(--hmi-accent-border);
  background: var(--hmi-accent-soft);
  color: var(--hmi-accent);
  font-size: 16px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  cursor: pointer;
  transition: transform 90ms ease, background-color 140ms ease;
}

.map-toggle.active {
  border-style: solid;
  background: var(--hmi-surface-1);
  border-color: var(--hmi-line-strong);
  color: var(--hmi-text-2);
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
