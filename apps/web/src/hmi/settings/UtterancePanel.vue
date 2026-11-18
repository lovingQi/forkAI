<template>
  <div class="panel">
    <article v-for="item in items" :key="item.key">
      <h3>{{ item.scene || item.key }}</h3>
      <p>默认：{{ item.default }}</p>
      <textarea v-model="drafts[item.key]" rows="2" />
      <div class="ops">
        <button type="button" class="hmi-btn" @click="preview(drafts[item.key])">试听</button>
        <button type="button" class="hmi-btn primary" @click="save(item)">保存</button>
        <button type="button" class="hmi-btn" @click="resetOne(item.key)">恢复默认</button>
      </div>
    </article>
    <button type="button" class="hmi-btn danger" @click="resetAll">全部重置</button>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getHmiUtterances, putHmiUtterance, resetHmiUtterances, type UtteranceItem } from '@/hmi/api/hmi'
import { useHmiStore } from '@/hmi/stores/hmi'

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
.panel { display: flex; flex-direction: column; gap: 16px; }
article { background: var(--hmi-bg); border-radius: 12px; padding: 12px; }
h3 { margin: 0 0 8px; }
p { margin: 0 0 8px; color: var(--hmi-muted); }
textarea { width: 100%; font-size: 18px; border-radius: 8px; border: 1px solid var(--hmi-line); }
.ops { display: flex; gap: 8px; margin-top: 8px; }
</style>
