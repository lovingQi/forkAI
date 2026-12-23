<template>
  <div class="grid">
    <div v-for="row in rows" :key="row.label" class="item hmi-card">
      <span class="label">{{ row.label }}</span>
      <strong class="val" :class="{ 'hmi-mono': row.mono }">{{ row.value }}</strong>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { getHmiInfo } from '@/hmi/api/hmi'
import { useRobotStore } from '@/stores/robot'
import { formatMapLabelPreserve2dExt } from '@/utils/telemetry'

const robot = useRobotStore()
const info = ref<Record<string, any>>({})
const rows = computed(() => [
  { label: '车辆编号', value: info.value.vehicleId || '-', mono: true },
  { label: '车名', value: robot.name || info.value.robot?.name || '-', mono: false },
  { label: '车型', value: robot.robotType || info.value.robot?.robotType || '-', mono: true },
  { label: '车端地址', value: robot.ip || info.value.robot?.ip || '-', mono: true },
  { label: '当前地图', value: formatMapLabelPreserve2dExt(robot.mapName || info.value.robot?.mapName) || '-', mono: false }
])

async function loadInfo() {
  try {
    info.value = await getHmiInfo()
  } catch {
    /* ignore */
  }
}

watch(() => robot.mapVersion, () => {
  void loadInfo()
})

onMounted(() => {
  void loadInfo()
})
</script>

<style scoped>
.grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.item {
  padding: 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.label {
  font-size: 14px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.val {
  font-size: 22px;
  font-weight: 800;
  color: var(--hmi-text);
  word-break: break-all;
}
</style>
