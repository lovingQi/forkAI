<template>
  <div class="grid">
    <div v-for="row in rows" :key="row.label" class="item hmi-card">
      <span class="label">{{ row.label }}</span>
      <strong class="val" :class="{ 'hmi-mono': row.mono }">{{ row.value }}</strong>
      <span v-if="row.sub" class="sub">{{ row.sub }}</span>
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
const liveIp = computed(() => String(info.value.network?.liveIp || info.value.robot?.liveIp || '').trim())
const jarvisIp = computed(() => String(robot.ip || info.value.robot?.ip || '').trim())
const ipSub = computed(() => {
  if (liveIp.value && jarvisIp.value && liveIp.value !== jarvisIp.value) {
    return `Jarvis 上报地址：${jarvisIp.value}（重启车端服务后同步）`
  }
  return ''
})
const rows = computed(() => [
  { label: '车辆编号', value: info.value.vehicleId || '-', mono: true, sub: '' },
  { label: '车名', value: robot.name || info.value.robot?.name || '-', mono: false, sub: '' },
  { label: '车型', value: robot.robotType || info.value.robot?.robotType || '-', mono: true, sub: '' },
  { label: '车端地址', value: liveIp.value || jarvisIp.value || '-', mono: true, sub: ipSub.value },
  { label: '当前地图', value: formatMapLabelPreserve2dExt(robot.mapName || info.value.robot?.mapName) || '-', mono: false, sub: '' }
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

.sub {
  font-size: 13px;
  color: var(--hmi-muted);
  line-height: 1.4;
}
</style>
