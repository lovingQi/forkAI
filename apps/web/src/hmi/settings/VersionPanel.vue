<template>
  <div class="grid">
    <div v-for="row in rows" :key="row.label" class="item hmi-card">
      <span class="label">{{ row.label }}</span>
      <strong class="val hmi-mono">{{ row.value }}</strong>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { getHmiInfo } from '@/hmi/api/hmi'

const version = __APP_VERSION__
const built = __BUILD_TIME__
const info = ref<Record<string, any>>({})

const rows = computed(() => [
  { label: '界面版本', value: version },
  { label: '构建时间', value: built },
  { label: 'core 版本', value: info.value.coreVersion || '-' },
  { label: '提交版本', value: info.value.gitCommit || '-' }
])

onMounted(async () => {
  info.value = await getHmiInfo()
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
  font-size: 20px;
  font-weight: 800;
  color: var(--hmi-text);
  word-break: break-all;
}
</style>
