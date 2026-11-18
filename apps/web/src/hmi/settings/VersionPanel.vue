<template>
  <dl>
    <dt>界面版本</dt><dd>{{ version }}</dd>
    <dt>构建时间</dt><dd>{{ built }}</dd>
    <dt>core 版本</dt><dd>{{ info.coreVersion || '-' }}</dd>
    <dt>提交</dt><dd>{{ info.gitCommit || '-' }}</dd>
  </dl>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { getHmiInfo } from '@/hmi/api/hmi'

const version = __APP_VERSION__
const built = __BUILD_TIME__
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
