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

    <section class="group hmi-panel" data-testid="wake-settings-card">
      <div class="vol-head">
        <h3>语音唤醒</h3>
        <span class="wake-status" :class="wakeStatusTone">{{ wakeStatusText }}</span>
      </div>

      <div class="wake-toggle-row">
        <span class="wake-desc">喊出唤醒词自动回复「好的，我在」并持续听取指令，无需手按</span>
        <div class="seg-group">
          <button
            type="button"
            class="hmi-btn seg-btn"
            :class="{ on: wakeEnabled }"
            @click="toggleWake(true)"
          >
            开启
          </button>
          <button
            type="button"
            class="hmi-btn seg-btn"
            :class="{ on: !wakeEnabled }"
            @click="toggleWake(false)"
          >
            关闭
          </button>
        </div>
      </div>

      <div class="wake-word-row">
        <label class="field-label" for="wake-word-input">唤醒词（2~12 个汉字）</label>
        <div class="word-input-line">
          <input
            id="wake-word-input"
            v-model="wakeWordInput"
            data-testid="wake-word-input"
            class="hmi-input word-input"
            type="text"
            maxlength="16"
            placeholder="例如：你好玖物"
            @keyup.enter="saveWakeWord"
          />
          <button
            type="button"
            class="hmi-btn primary"
            data-testid="wake-word-save"
            :disabled="savingWakeWord"
            @click="saveWakeWord"
          >
            {{ savingWakeWord ? '保存中…' : '保存唤醒词' }}
          </button>
        </div>
        <div class="preset-row">
          <span class="preset-label">快捷填充：</span>
          <button
            v-for="preset in wakeWordPresets"
            :key="preset"
            type="button"
            class="preset-chip"
            @click="applyWakePreset(preset)"
          >
            {{ preset }}
          </button>
        </div>
      </div>

      <div class="wake-sub-grid">
        <div class="sub-block">
          <span class="field-label">唤醒灵敏度</span>
          <div class="btn-row">
            <button
              v-for="item in sensitivities"
              :key="item.value"
              type="button"
              class="hmi-btn"
              :class="{ on: wakeSensitivity === item.value }"
              @click="save({ wakeSensitivity: item.value })"
            >
              {{ item.label }}
            </button>
          </div>
        </div>

        <div class="sub-block">
          <span class="field-label">连续对话窗口（免重复唤醒）</span>
          <div class="btn-row">
            <button
              v-for="item in continuousOptions"
              :key="item.value"
              type="button"
              class="hmi-btn hmi-num"
              :class="{ on: wakeContinuous === item.value }"
              @click="save({ wakeContinuousSeconds: item.value })"
            >
              {{ item.label }}
            </button>
          </div>
        </div>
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
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getWakeStatus, putHmiSettings, type HmiSettings, type WakeSensitivity } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

const hmi = useHmiStore()
const theme = ref(hmi.settings.theme)
const volume = ref(hmi.settings.volume)
const idle = ref(hmi.settings.idleSeconds)
const wakeEnabled = ref(hmi.settings.wakeEnabled)
const wakeWordInput = ref(hmi.settings.wakeWord)
const wakeSensitivity = ref<WakeSensitivity>(hmi.settings.wakeSensitivity)
const wakeContinuous = ref(hmi.settings.wakeContinuousSeconds)
const savingWakeWord = ref(false)
const kwsAvailable = ref<boolean | null>(null)
const kwsError = ref('')

const wakeWordPresets = ['你好玖物', '玖物玖物', '你好小叉']
const sensitivities: Array<{ value: WakeSensitivity; label: string }> = [
  { value: 'low', label: '低（防误触）' },
  { value: 'medium', label: '中（推荐）' },
  { value: 'high', label: '高（远场）' }
]
const continuousOptions = [
  { value: 0, label: '单轮' },
  { value: 10, label: '10 秒' },
  { value: 15, label: '15 秒' },
  { value: 30, label: '30 秒' }
]
const idles = [
  { value: 0, label: '从不' },
  { value: 30, label: '30 秒' },
  { value: 60, label: '60 秒' },
  { value: 120, label: '2 分钟' },
  { value: 300, label: '5 分钟' },
  { value: 600, label: '10 分钟' }
]

const wakeStatusTone = computed(() => {
  if (!wakeEnabled.value) return 'muted'
  if (kwsAvailable.value === false) return 'warn'
  return 'ok'
})
const wakeStatusText = computed(() => {
  if (!wakeEnabled.value) return '已关闭'
  if (kwsAvailable.value === false) return kwsError.value ? `模型未就绪：${kwsError.value}` : '离线唤醒模型未就绪'
  return `已就绪 · 当前「${hmi.settings.wakeWord}」`
})

async function refreshWakeStatus() {
  try {
    const st = await getWakeStatus()
    kwsAvailable.value = st.available
    kwsError.value = st.error || ''
  } catch {
    /* ignore */
  }
}

async function save(patch: Partial<HmiSettings>) {
  try {
    const next = await putHmiSettings(patch)
    hmi.onEvent({
      theme: next.theme,
      volume: next.volume,
      idleSeconds: next.idleSeconds,
      standbyPoint: next.standbyPoint,
      hasPassword: next.hasPassword,
      wakeEnabled: next.wakeEnabled,
      wakeWord: next.wakeWord,
      wakeSensitivity: next.wakeSensitivity,
      wakeContinuousSeconds: next.wakeContinuousSeconds
    })
    theme.value = hmi.settings.theme
    volume.value = hmi.settings.volume
    idle.value = hmi.settings.idleSeconds
    wakeEnabled.value = hmi.settings.wakeEnabled
    wakeWordInput.value = hmi.settings.wakeWord
    wakeSensitivity.value = hmi.settings.wakeSensitivity
    wakeContinuous.value = hmi.settings.wakeContinuousSeconds
    if ('wakeWord' in patch || 'wakeSensitivity' in patch || 'wakeEnabled' in patch) {
      void refreshWakeStatus()
    }
    return true
  } catch (e: any) {
    const data = e?.response?.data || {}
    ElMessage.error(data.detail || data.error || '保存失败')
    return false
  }
}

async function toggleWake(on: boolean) {
  if (wakeEnabled.value === on) return
  const ok = await save({ wakeEnabled: on })
  if (ok) ElMessage.success(on ? '已开启语音唤醒' : '已关闭语音唤醒')
}

async function saveWakeWord() {
  const trimmed = wakeWordInput.value.trim()
  if (!trimmed) {
    ElMessage.warning('请输入唤醒词')
    return
  }
  savingWakeWord.value = true
  try {
    const ok = await save({ wakeWord: trimmed })
    if (ok) ElMessage.success(`唤醒词已更新为「${hmi.settings.wakeWord}」并实时生效`)
  } finally {
    savingWakeWord.value = false
  }
}

function applyWakePreset(preset: string) {
  wakeWordInput.value = preset
  void saveWakeWord()
}

onMounted(() => {
  void refreshWakeStatus()
})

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

.wake-status {
  font-size: 14px;
  font-weight: 700;
  padding: 4px 12px;
  border-radius: 999px;
}
.wake-status.ok {
  background: rgba(34, 197, 94, 0.14);
  color: #16a34a;
}
.wake-status.warn {
  background: rgba(245, 158, 11, 0.16);
  color: #d97706;
}
.wake-status.muted {
  background: var(--hmi-surface-2);
  color: var(--hmi-muted);
}

.wake-toggle-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}
.wake-desc {
  font-size: 14px;
  color: var(--hmi-muted);
}
.seg-group {
  display: flex;
  gap: 8px;
}
.seg-btn {
  min-width: 84px;
  padding: 0 18px;
}

.wake-word-row {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.field-label {
  font-size: 14px;
  font-weight: 700;
  color: var(--hmi-muted);
}
.word-input-line {
  display: flex;
  gap: 10px;
  align-items: center;
}
.word-input {
  flex: 1;
  min-width: 0;
  height: 46px;
  padding: 0 14px;
  border-radius: 12px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 17px;
  font-weight: 700;
}
.preset-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.preset-label {
  font-size: 13px;
  color: var(--hmi-muted);
}
.preset-chip {
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
}
.preset-chip:active {
  transform: scale(0.96);
}

.wake-sub-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.sub-block {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.btn-row {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.btn-row .hmi-btn {
  flex: 1;
  min-width: 72px;
  padding: 0 10px;
}
</style>
