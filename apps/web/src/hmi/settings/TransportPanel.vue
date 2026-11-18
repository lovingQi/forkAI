<template>
  <div class="panel">
    <p>待机点：{{ hmi.settings.standbyPoint || '未设置' }}</p>
    <HmiPointPicker v-model="point" />
    <button type="button" class="hmi-btn primary" @click="save">保存待机点</button>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { putHmiSettings } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import HmiPointPicker from '@/hmi/components/HmiPointPicker.vue'

const hmi = useHmiStore()
const point = ref(hmi.settings.standbyPoint || '')

async function save() {
  try {
    const next = await putHmiSettings({ standbyPoint: point.value || null })
    hmi.onEvent({ standbyPoint: next.standbyPoint })
    ElMessage.success('已保存')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || '保存失败')
  }
}
</script>

<style scoped>
.panel { display: flex; flex-direction: column; gap: 12px; }
</style>
