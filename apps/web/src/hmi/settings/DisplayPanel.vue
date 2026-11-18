<template>
  <div class="panel">
    <p>主题</p>
    <div class="row">
      <button type="button" class="hmi-btn" :class="{ on: theme === 'light' }" @click="save({ theme: 'light' })">浅色</button>
      <button type="button" class="hmi-btn" :class="{ on: theme === 'dark' }" @click="save({ theme: 'dark' })">深色</button>
    </div>
    <p>音量 {{ volume }}</p>
    <input v-model.number="volume" type="range" min="0" max="100" step="5" @change="save({ volume })" />
    <button type="button" class="hmi-btn" @click="preview">试听</button>
    <p>待机时间</p>
    <div class="row">
      <button
        v-for="item in idles"
        :key="item.value"
        type="button"
        class="hmi-btn"
        :class="{ on: idle === item.value }"
        @click="save({ idleSeconds: item.value })"
      >
        {{ item.label }}
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { putHmiSettings, type HmiSettings } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'

const hmi = useHmiStore()
const theme = ref(hmi.settings.theme)
const volume = ref(hmi.settings.volume)
const idle = ref(hmi.settings.idleSeconds)
const idles = [
  { value: 0, label: '从不' },
  { value: 30, label: '30 秒' },
  { value: 60, label: '60 秒' },
  { value: 120, label: '2 分钟' },
  { value: 300, label: '5 分钟' },
  { value: 600, label: '10 分钟' }
]

async function save(patch: Partial<HmiSettings>) {
  try {
    const next = await putHmiSettings(patch)
    hmi.onEvent({
      theme: next.theme,
      volume: next.volume,
      idleSeconds: next.idleSeconds,
      standbyPoint: next.standbyPoint,
      hasPassword: next.hasPassword
    })
    theme.value = hmi.settings.theme
    volume.value = hmi.settings.volume
    idle.value = hmi.settings.idleSeconds
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || '保存失败')
  }
}

function preview() {
  if (!('speechSynthesis' in window)) return
  const utter = new SpeechSynthesisUtterance('这是当前音量')
  utter.lang = 'zh-CN'
  utter.volume = Math.min(1, Math.max(0, volume.value / 100))
  window.speechSynthesis.cancel()
  window.speechSynthesis.speak(utter)
}
</script>

<style scoped>
.panel { display: flex; flex-direction: column; gap: 12px; }
.row { display: flex; flex-wrap: wrap; gap: 8px; }
.on { background: var(--hmi-accent); color: var(--hmi-accent-text); }
input { width: 100%; }
</style>
