<template>
  <div class="panel">
    <section class="group hmi-panel">
      <h3>界面主题</h3>
      <div class="theme-grid">
        <button type="button" class="theme-card" :class="{ on: theme === 'light' }" @click="save({ theme: 'light' })">
          <div class="preview pv-light" aria-hidden="true">
            <span class="pv-bar"></span>
            <div class="pv-body">
              <span class="pv-side"></span>
              <span class="pv-main accent"></span>
              <span class="pv-main"></span>
            </div>
          </div>
          <div class="theme-foot">
            <HmiIcon name="sun" :size="20" />
            <span>浅色</span>
            <span class="theme-hint" aria-hidden="true">厂房强光高对比</span>
          </div>
        </button>

        <button type="button" class="theme-card" :class="{ on: theme === 'dark' }" @click="save({ theme: 'dark' })">
          <div class="preview pv-dark" aria-hidden="true">
            <span class="pv-bar"></span>
            <div class="pv-body">
              <span class="pv-side"></span>
              <span class="pv-main accent"></span>
              <span class="pv-main"></span>
            </div>
          </div>
          <div class="theme-foot">
            <HmiIcon name="moon" :size="20" />
            <span>深色</span>
            <span class="theme-hint" aria-hidden="true">深空石墨座舱</span>
          </div>
        </button>
      </div>
    </section>

    <section class="group hmi-panel">
      <div class="vol-head">
        <h3>播报音量</h3>
        <strong class="vol-val hmi-num">{{ volume }}%</strong>
      </div>
      <div class="vol-row">
        <HmiIcon name="volume" :size="24" class="vol-ico" />
        <input v-model.number="volume" type="range" min="0" max="100" step="5" @change="save({ volume })" />
        <button type="button" class="hmi-btn" @click="preview">
          <HmiIcon name="play" :size="18" />
          <span>试听</span>
        </button>
      </div>
    </section>

    <section class="group hmi-panel">
      <h3>自动进入待机眼睛</h3>
      <div class="idle-grid">
        <button
          v-for="item in idles"
          :key="item.value"
          type="button"
          class="hmi-btn hmi-num"
          :class="{ on: idle === item.value }"
          @click="save({ idleSeconds: item.value })"
        >
          {{ item.label }}
        </button>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { putHmiSettings, type HmiSettings } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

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
.panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.group {
  padding: 20px 22px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.group h3 {
  margin: 0;
  font-size: 18px;
  font-weight: 800;
}

.theme-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.theme-card {
  padding: 14px;
  border-radius: 20px;
  border: 2px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  display: flex;
  flex-direction: column;
  gap: 12px;
  text-align: left;
  cursor: pointer;
  box-shadow: var(--hmi-chamfer);
  transition: transform 90ms ease, border-color 140ms ease, box-shadow 140ms ease;
}

.theme-card:active {
  transform: scale(0.98);
}

.theme-card.on {
  border-color: var(--hmi-accent);
  box-shadow: 0 0 0 3px var(--hmi-accent-soft), var(--hmi-shadow);
}

.preview {
  height: 92px;
  border-radius: 14px;
  padding: 10px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  border: 1px solid rgba(15, 29, 54, 0.12);
}

.pv-light { background: #e9eff6; }
.pv-dark { background: #090e18; border-color: rgba(148, 163, 184, 0.22); }

.pv-bar {
  height: 12px;
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.9);
}

.pv-dark .pv-bar { background: #162033; }

.pv-body {
  flex: 1;
  display: grid;
  grid-template-columns: 1.1fr 1fr 1fr;
  gap: 8px;
}

.pv-side,
.pv-main {
  border-radius: 8px;
  background: #ffffff;
}

.pv-dark .pv-side,
.pv-dark .pv-main {
  background: #172235;
}

.pv-main.accent {
  background: linear-gradient(145deg, #162b63 0%, #2563eb 100%);
}

.theme-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 19px;
  font-weight: 800;
}

.theme-hint {
  margin-left: auto;
  font-size: 14px;
  font-weight: 500;
  color: var(--hmi-muted);
}

.vol-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
}

.vol-val {
  font-size: 24px;
  font-weight: 800;
  color: var(--hmi-accent);
}

.vol-row {
  display: flex;
  align-items: center;
  gap: 16px;
}

.vol-row input[type='range'] {
  flex: 1;
  width: auto;
  min-width: 0;
}

.vol-row .hmi-btn {
  flex-shrink: 0;
  white-space: nowrap;
  padding: 0 24px;
}

.vol-ico {
  color: var(--hmi-accent);
}

.idle-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
</style>
