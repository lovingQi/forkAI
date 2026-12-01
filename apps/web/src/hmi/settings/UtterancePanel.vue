<template>
  <div class="panel">
    <div class="bar">
      <span class="tip">修改播报语时请保留原占位符（如 <code class="hmi-mono">{name}</code>），长度 1～80 字。</span>
      <button type="button" class="hmi-btn soft-danger reset-all" @click="resetAll">
        <HmiIcon name="refresh" :size="18" />
        <span>全部重置</span>
      </button>
    </div>

    <article v-for="item in items" :key="item.key" class="item hmi-card">
      <div class="item-head">
        <h3>{{ item.scene || item.key }}</h3>
        <span class="def-chip">默认：{{ item.default }}</span>
      </div>
      <textarea v-model="drafts[item.key]" rows="2" class="text-area" />
      <div class="ops">
        <button type="button" class="hmi-btn sm" @click="preview(drafts[item.key])">
          <HmiIcon name="volume" :size="18" />
          <span>试听</span>
        </button>
        <button type="button" class="hmi-btn sm" @click="resetOne(item.key)">恢复默认</button>
        <button type="button" class="hmi-btn sm primary" @click="save(item)">
          <HmiIcon name="save" :size="18" />
          <span>保存</span>
        </button>
      </div>
    </article>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getHmiUtterances, putHmiUtterance, resetHmiUtterances, type UtteranceItem } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

const hmi = useHmiStore()
const items = ref<UtteranceItem[]>([])
const drafts = reactive<Record<string, string>>({})

function marks(text: string) {
  return [...String(text || '').matchAll(/\{[A-Za-z0-9_]+\}/g)].map((m) => m[0]).sort().join(',')
}

function preview(text: string) {
  if (!('speechSynthesis' in window)) return
  const utter = new SpeechSynthesisUtterance(text.replace(/\{[A-Za-z0-9_]+\}/g, '某'))
  utter.lang = 'zh-CN'
  utter.volume = Math.min(1, Math.max(0, hmi.settings.volume / 100))
  window.speechSynthesis.cancel()
  window.speechSynthesis.speak(utter)
}

async function reload() {
  items.value = await getHmiUtterances()
  for (const item of items.value) drafts[item.key] = item.text
}

async function save(item: UtteranceItem) {
  const text = drafts[item.key] || ''
  if (marks(text) !== marks(item.default) || text.length < 1 || text.length > 80) {
    ElMessage.warning('占位符必须和默认话术一致，长度 1 到 80 字')
    return
  }
  await putHmiUtterance(item.key, text)
  await reload()
  ElMessage.success('已保存')
}

async function resetOne(key: string) {
  await putHmiUtterance(key, null)
  await reload()
}

async function resetAll() {
  await resetHmiUtterances()
  await reload()
}

onMounted(reload)
</script>

<style scoped>
.panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.tip {
  font-size: 15px;
  color: var(--hmi-muted);
}

.reset-all {
  min-height: 54px;
  padding: 0 18px;
  flex-shrink: 0;
}

.item {
  flex-shrink: 0;
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.item-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.item-head h3 {
  margin: 0;
  font-size: 19px;
  font-weight: 800;
}

.def-chip {
  font-size: 14px;
  color: var(--hmi-muted);
  padding: 3px 10px;
  border-radius: 8px;
  background: var(--hmi-surface-1);
  border: 1px solid var(--hmi-line);
}

.text-area {
  width: 100%;
  box-sizing: border-box;
  padding: 12px 16px;
  border-radius: 14px;
  font-size: 18px;
  line-height: 1.5;
  resize: vertical;
}

.ops {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.sm {
  min-height: 54px;
  padding: 0 20px;
  font-size: 17px;
}
</style>
