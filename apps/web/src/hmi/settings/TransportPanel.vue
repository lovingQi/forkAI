<template>
  <div class="panel">
    <div class="current hmi-card">
      <span class="ico"><HmiIcon name="standby" :size="28" /></span>
      <div>
        <span class="lbl">当前默认待机点</span>
        <strong>{{ hmi.settings.standbyPoint || '未设置' }}</strong>
      </div>
    </div>

    <div class="picker-box hmi-panel">
      <h3>选择待机点位</h3>
      <HmiPointPicker v-model="point" default-map-open />
    </div>

    <div class="foot">
      <button type="button" class="hmi-btn primary save-btn" @click="save">
        <HmiIcon name="save" :size="20" />
        <span>保存待机点</span>
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { putHmiSettings } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import HmiPointPicker from '@/hmi/components/HmiPointPicker.vue'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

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
.panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.current {
  padding: 18px 22px;
  display: flex;
  align-items: center;
  gap: 16px;
}

.ico {
  width: 56px;
  height: 56px;
  border-radius: 16px;
  background: var(--hmi-accent-soft);
  border: 1px solid var(--hmi-accent-border);
  color: var(--hmi-accent);
  display: grid;
  place-items: center;
}

.lbl {
  display: block;
  font-size: 14px;
  font-weight: 700;
  color: var(--hmi-muted);
  margin-bottom: 3px;
}

.current strong {
  font-size: 24px;
  font-weight: 800;
}

.picker-box {
  padding: 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.picker-box h3 {
  margin: 0;
  font-size: 18px;
  font-weight: 800;
}

.foot {
  display: flex;
  justify-content: flex-end;
}

.save-btn {
  min-width: 220px;
}
</style>
