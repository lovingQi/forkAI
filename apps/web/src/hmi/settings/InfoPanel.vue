<template>
  <dl>
    <dt>车辆编号</dt><dd>{{ info.vehicleId || '-' }}</dd>
    <dt>车名</dt><dd>{{ info.robot?.name || '-' }}</dd>
    <dt>车型</dt><dd>{{ info.robot?.robotType || '-' }}</dd>
    <dt>地址</dt><dd>{{ info.robot?.ip || '-' }}</dd>
    <dt>当前地图</dt><dd>{{ info.robot?.mapName || '-' }}</dd>
  </dl>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getHmiInfo } from '@/hmi/api/hmi'

const info = ref<Record<string, any>>({})
onMounted(async () => {
  info.value = await getHmiInfo()
})
</script>

<style scoped>
dl { display: grid; grid-template-columns: 140px 1fr; gap: 12px 16px; margin: 0; }
dt { color: var(--hmi-muted); }
dd { margin: 0; }
</style>
