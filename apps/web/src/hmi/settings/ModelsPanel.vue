<template>
  <div class="panel" data-testid="hmi-models-panel">
    <section class="group hmi-panel">
      <div class="group-head">
        <div>
          <h3>语音模型总览</h3>
          <p class="hint">修改后立即持久化并同步至全车语音链路与远程控制台</p>
        </div>
        <button
          type="button"
          class="hmi-btn"
          data-testid="hmi-models-probe"
          :disabled="probing || loading"
          @click="probeModels"
        >
          <HmiIcon name="refresh" :size="18" />
          <span>{{ probing ? '测速中…' : '测速探测' }}</span>
        </button>
      </div>
      <div v-if="loadError" class="err-banner">{{ loadError }}</div>
      <div class="summary-grid">
        <div class="sum-item">
          <span class="lbl">识别（ASR）</span>
          <strong class="val">{{ currentLabel(asrItems, asrModel) }}</strong>
        </div>
        <div class="sum-item">
          <span class="lbl">理解（LLM）</span>
          <strong class="val">{{ currentLabel(llmItems, llmModel) }}</strong>
        </div>
        <div class="sum-item">
          <span class="lbl">合成（TTS）</span>
          <strong class="val">{{ currentLabel(ttsItems, ttsModel) }}</strong>
        </div>
        <div class="sum-item">
          <span class="lbl">播报音色</span>
          <strong class="val">{{ currentLabel(ttsVoiceItems, ttsVoice) }}</strong>
        </div>
      </div>
    </section>

    <section class="group hmi-panel" data-testid="hmi-models-asr">
      <div class="group-head">
        <h3>语音识别（ASR）</h3>
        <span class="tag hmi-num">{{ asrItems.length }} 个可选</span>
      </div>
      <div class="choice-grid">
        <button
          v-for="it in asrItems"
          :key="it.id"
          type="button"
          class="choice-card"
          :class="{ on: asrModel === it.id }"
          :disabled="saving"
          @click="selectAsr(it.id)"
        >
          <div class="choice-top">
            <strong class="choice-name">{{ it.name }}</strong>
            <span v-if="it.latencyMs != null" class="lat ok hmi-num">{{ it.latencyMs }}ms</span>
            <span v-else-if="it.error" class="lat err">{{ it.error }}</span>
          </div>
          <span class="choice-id hmi-mono">{{ shortName(it.id) }}</span>
        </button>
      </div>
    </section>

    <section class="group hmi-panel" data-testid="hmi-models-llm">
      <div class="group-head">
        <h3>大模型理解（LLM）</h3>
        <span class="tag hmi-num">{{ llmItems.length }} 个可选</span>
      </div>
      <div class="choice-grid">
        <button
          v-for="it in llmItems"
          :key="it.id"
          type="button"
          class="choice-card"
          :class="{ on: llmModel === it.id }"
          :disabled="saving"
          @click="selectLlm(it.id)"
        >
          <div class="choice-top">
            <strong class="choice-name">{{ it.name }}</strong>
            <span v-if="it.latencyMs != null" class="lat ok hmi-num">{{ it.latencyMs }}ms</span>
            <span v-else-if="it.error" class="lat err">{{ it.error }}</span>
          </div>
          <span class="choice-id hmi-mono">{{ shortName(it.id) }}</span>
        </button>
      </div>

      <div class="policy-grid">
        <div class="policy-item">
          <div class="policy-meta">
            <span class="field-label">规则快路径</span>
            <span class="policy-desc">简单单句本地规则秒级命中，关闭后非急停句全部交由 LLM</span>
          </div>
          <div class="seg-group">
            <button
              type="button"
              class="hmi-btn seg-btn"
              data-testid="hmi-rules-on"
              :class="{ on: nluRulesEnabled }"
              :disabled="saving"
              @click="toggleRules(true)"
            >
              开启
            </button>
            <button
              type="button"
              class="hmi-btn seg-btn"
              data-testid="hmi-rules-off"
              :class="{ on: !nluRulesEnabled }"
              :disabled="saving"
              @click="toggleRules(false)"
            >
              全 LLM
            </button>
          </div>
        </div>

        <div class="policy-item">
          <div class="policy-meta">
            <span class="field-label">LLM 思考模式</span>
            <span class="policy-desc">直出响应最快；开启思考会增加推理耗时，适合复杂复合句</span>
          </div>
          <div class="seg-group">
            <button
              type="button"
              class="hmi-btn seg-btn"
              data-testid="hmi-thinking-off"
              :class="{ on: !llmThinkingEnabled }"
              :disabled="saving"
              @click="toggleThinking(false)"
            >
              直出
            </button>
            <button
              type="button"
              class="hmi-btn seg-btn"
              data-testid="hmi-thinking-on"
              :class="{ on: llmThinkingEnabled }"
              :disabled="saving"
              @click="toggleThinking(true)"
            >
              思考
            </button>
          </div>
        </div>

        <div class="policy-item">
          <div class="policy-meta">
            <span class="field-label">单句最多拆解意图数</span>
            <span class="policy-desc">限制单次复合指令最多拆分的动作步数（1 ~ 8）</span>
          </div>
          <div class="stepper">
            <button
              type="button"
              class="hmi-btn step-btn"
              data-testid="hmi-max-intents-dec"
              :disabled="saving || nluMaxIntents <= 1"
              @click="stepMaxIntents(-1)"
            >
              <HmiIcon name="minus" :size="20" />
            </button>
            <strong class="step-val hmi-num" data-testid="hmi-max-intents-val">{{ nluMaxIntents }}</strong>
            <button
              type="button"
              class="hmi-btn step-btn"
              data-testid="hmi-max-intents-inc"
              :disabled="saving || nluMaxIntents >= 8"
              @click="stepMaxIntents(1)"
            >
              <HmiIcon name="plus" :size="20" />
            </button>
          </div>
        </div>
      </div>
    </section>

    <section class="group hmi-panel" data-testid="hmi-models-tts">
      <div class="group-head">
        <h3>语音合成（TTS）与音色</h3>
        <span class="tag hmi-num">{{ cacheHint }}</span>
      </div>

      <div class="sub-block">
        <span class="field-label">合成引擎</span>
        <div class="choice-grid">
          <button
            v-for="it in ttsItems"
            :key="it.id"
            type="button"
            class="choice-card"
            :class="{ on: ttsModel === it.id }"
            :disabled="saving"
            @click="selectTts(it.id)"
          >
            <div class="choice-top">
              <strong class="choice-name">{{ it.name }}</strong>
            </div>
            <span class="choice-id hmi-mono">{{ shortName(it.id) }}</span>
          </button>
        </div>
      </div>

      <div v-if="ttsVoiceItems.length" class="sub-block">
        <span class="field-label">播报音色</span>
        <div class="voice-grid">
          <button
            v-for="it in ttsVoiceItems"
            :key="it.id"
            type="button"
            class="hmi-btn voice-btn"
            :class="{ on: ttsVoice === it.id }"
            :disabled="saving"
            @click="selectVoice(it.id)"
          >
            {{ it.name }}
          </button>
        </div>
      </div>

      <div class="cache-row">
        <span class="policy-desc">预热会提前缓存常用播报短语，降低现场播报延迟</span>
        <div class="cache-actions">
          <button
            type="button"
            class="hmi-btn"
            data-testid="hmi-tts-clear"
            :disabled="cacheBusy"
            @click="onClearCache"
          >
            {{ cacheBusy ? '清理中…' : '清理缓存' }}
          </button>
          <button
            type="button"
            class="hmi-btn primary"
            data-testid="hmi-tts-prewarm"
            :disabled="prewarming"
            @click="onPrewarm"
          >
            {{ prewarming ? cacheHint : '预热当前音色' }}
          </button>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  clearTtsCache,
  getTtsCache,
  getVoiceProviders,
  setVoiceProviders,
  startTtsPrewarm,
  type VoiceProviderItem
} from '@/api/http'
import HmiIcon from '@/hmi/components/HmiIcon.vue'

const loading = ref(false)
const probing = ref(false)
const saving = ref(false)
const loadError = ref('')
const asrModel = ref('')
const ttsModel = ref('')
const ttsVoice = ref('')
const llmModel = ref('')
const nluRulesEnabled = ref(true)
const llmThinkingEnabled = ref(false)
const nluMaxIntents = ref(5)
const asrItems = ref<VoiceProviderItem[]>([])
const ttsItems = ref<VoiceProviderItem[]>([])
const ttsVoiceItems = ref<VoiceProviderItem[]>([])
const llmItems = ref<VoiceProviderItem[]>([])

const cacheBusy = ref(false)
const prewarming = ref(false)
const cacheFiles = ref(0)
const prewarmTotal = ref(0)
const prewarmDone = ref(0)
let cachePoll: number | null = null
let loadAbort: AbortController | null = null
let loadSeq = 0

const cacheHint = computed(() => {
  if (prewarming.value && prewarmTotal.value > 0) {
    return `预热 ${prewarmDone.value}/${prewarmTotal.value}`
  }
  if (prewarming.value) return '预热中…'
  return `缓存 ${cacheFiles.value} 条`
})

function shortName(id: string) {
  return id.split('/').pop() || id
}

function currentLabel(items: VoiceProviderItem[], selected: string) {
  const hit = items.find((it) => it.id === selected)
  return hit?.name || (selected ? shortName(selected) : '—')
}

function ensureSelected(items: VoiceProviderItem[], selected: string): VoiceProviderItem[] {
  if (!selected || items.some((it) => it.id === selected)) return items
  return [{ id: selected, name: shortName(selected), latencyMs: null, error: null }, ...items]
}

function mergeLatencies(current: VoiceProviderItem[], incoming: VoiceProviderItem[]): VoiceProviderItem[] {
  const byId = new Map<string, VoiceProviderItem>()
  for (const it of current) byId.set(it.id, { ...it })
  for (const it of incoming) {
    const prev = byId.get(it.id)
    byId.set(it.id, prev ? { ...prev, name: it.name || prev.name, latencyMs: it.latencyMs, error: it.error } : { ...it })
  }
  const out: VoiceProviderItem[] = []
  const seen = new Set<string>()
  for (const it of incoming) {
    const merged = byId.get(it.id)
    if (merged && !seen.has(it.id)) {
      out.push(merged)
      seen.add(it.id)
    }
  }
  for (const it of current) {
    if (!seen.has(it.id)) {
      out.push(byId.get(it.id)!)
      seen.add(it.id)
    }
  }
  return out
}

function notifyProviders() {
  window.dispatchEvent(new Event('forkai-providers-changed'))
}

async function loadProviders(probe: boolean) {
  loadAbort?.abort()
  loadAbort = new AbortController()
  const seq = ++loadSeq
  const signal = loadAbort.signal
  if (probe) probing.value = true
  else loading.value = true
  loadError.value = ''
  try {
    const data = await getVoiceProviders(probe, signal)
    if (seq !== loadSeq) return
    if (probe) {
      asrItems.value = ensureSelected(mergeLatencies(asrItems.value, data.asr.items || []), asrModel.value)
      ttsItems.value = ensureSelected(data.tts?.items || ttsItems.value, ttsModel.value)
      ttsVoiceItems.value = ensureSelected(data.ttsVoice?.items || ttsVoiceItems.value, ttsVoice.value)
      // LLM 测速后直接采用后端按实测延迟升序排好的列表（延迟低的自动排最前）
      llmItems.value = ensureSelected(data.llm.items || llmItems.value, llmModel.value)
      ElMessage.success('模型延迟探测完成，已按延迟从低到高排序')
    } else {
      asrItems.value = ensureSelected(data.asr.items || [], data.asr.selected || asrModel.value)
      ttsItems.value = ensureSelected(data.tts?.items || [], data.tts?.selected || ttsModel.value)
      ttsVoiceItems.value = ensureSelected(data.ttsVoice?.items || [], data.ttsVoice?.selected || ttsVoice.value)
      llmItems.value = ensureSelected(data.llm.items || [], data.llm.selected || llmModel.value)
      if (data.asr.selected) asrModel.value = data.asr.selected
      if (data.tts?.selected) ttsModel.value = data.tts.selected
      if (data.ttsVoice?.selected) ttsVoice.value = data.ttsVoice.selected
      if (data.llm.selected) llmModel.value = data.llm.selected
      if (typeof data.nluRulesEnabled === 'boolean') nluRulesEnabled.value = data.nluRulesEnabled
      if (typeof data.nluMaxIntents === 'number') nluMaxIntents.value = data.nluMaxIntents
      if (typeof data.llmThinkingEnabled === 'boolean') llmThinkingEnabled.value = data.llmThinkingEnabled
    }
  } catch (e: any) {
    if (seq !== loadSeq || signal.aborted || e?.code === 'ERR_CANCELED' || e?.name === 'CanceledError') return
    const msg = e?.response?.data?.error || e?.message || (probe ? '延迟探测失败' : '无法读取语音模型配置')
    if (probe) ElMessage.warning(msg)
    else loadError.value = msg
  } finally {
    if (seq === loadSeq) {
      loading.value = false
      probing.value = false
    }
  }
}

function probeModels() {
  void loadProviders(true)
}

async function applyPatch(
  patch: Parameters<typeof setVoiceProviders>[0],
  okMsg: string,
  reloadAfter = false
) {
  saving.value = true
  try {
    const res = await setVoiceProviders(patch)
    if (res.asrModel) asrModel.value = res.asrModel
    if (res.ttsModel) ttsModel.value = res.ttsModel
    if (res.ttsVoice) ttsVoice.value = res.ttsVoice
    if (res.llmModel) llmModel.value = res.llmModel
    if (typeof res.nluRulesEnabled === 'boolean') nluRulesEnabled.value = res.nluRulesEnabled
    if (typeof res.nluMaxIntents === 'number') nluMaxIntents.value = res.nluMaxIntents
    if (typeof res.llmThinkingEnabled === 'boolean') llmThinkingEnabled.value = res.llmThinkingEnabled
    notifyProviders()
    if (reloadAfter) await loadProviders(false)
    ElMessage.success(okMsg)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || e?.message || '保存模型配置失败')
  } finally {
    saving.value = false
  }
}

function selectAsr(id: string) {
  if (!id || id === asrModel.value) return
  void applyPatch({ asrModel: id }, '已切换语音识别模型')
}

function selectLlm(id: string) {
  if (!id || id === llmModel.value) return
  void applyPatch({ llmModel: id }, '已切换大模型')
}

function selectTts(id: string) {
  if (!id || id === ttsModel.value) return
  void applyPatch({ ttsModel: id }, '已切换语音合成引擎', true)
}

function selectVoice(id: string) {
  if (!id || id === ttsVoice.value) return
  void applyPatch({ ttsVoice: id }, '已切换播报音色')
}

function toggleRules(on: boolean) {
  if (nluRulesEnabled.value === on) return
  void applyPatch({ nluRulesEnabled: on }, on ? '已开启规则快路径' : '已切换为全 LLM 解析')
}

function toggleThinking(on: boolean) {
  if (llmThinkingEnabled.value === on) return
  void applyPatch({ llmThinkingEnabled: on }, on ? '已开启 LLM 思考模式' : '已切换为直出模式')
}

function stepMaxIntents(delta: number) {
  const next = Math.max(1, Math.min(8, nluMaxIntents.value + delta))
  if (next === nluMaxIntents.value) return
  void applyPatch({ nluMaxIntents: next }, `单句最多拆解意图数已设为 ${next}`)
}

function applyCache(data: {
  files?: number
  removed?: number
  prewarm?: { running?: boolean; total?: number; hit?: number; synthesized?: number }
}) {
  cacheFiles.value = Number(data?.files || 0)
  const pw = data?.prewarm
  prewarming.value = Boolean(pw?.running)
  prewarmTotal.value = Number(pw?.total || 0)
  prewarmDone.value = Number(pw?.hit || 0) + Number(pw?.synthesized || 0)
}

function stopCachePoll() {
  if (cachePoll != null) {
    window.clearInterval(cachePoll)
    cachePoll = null
  }
}

function startCachePoll() {
  if (cachePoll != null) return
  cachePoll = window.setInterval(() => {
    void refreshCache()
  }, 1500)
}

async function refreshCache() {
  try {
    const data = await getTtsCache()
    applyCache(data)
    if (data.prewarm?.running) startCachePoll()
    else stopCachePoll()
  } catch {
    /* ignore */
  }
}

async function onClearCache() {
  try {
    await ElMessageBox.confirm(
      '将删除全部已缓存的 TTS 音频，下次播报会重新合成。正在进行的预热也会停止。',
      '清理 TTS 缓存',
      { type: 'warning', confirmButtonText: '清理', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  cacheBusy.value = true
  try {
    const data = await clearTtsCache()
    applyCache(data)
    stopCachePoll()
    ElMessage.success(`已清理 ${data.removed ?? 0} 条缓存`)
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || e?.message || '清理缓存失败')
  } finally {
    cacheBusy.value = false
  }
}

async function onPrewarm() {
  try {
    const data = await startTtsPrewarm()
    applyCache(data)
    startCachePoll()
    ElMessage.success('已开始预热当前音色')
  } catch (e: any) {
    if (e?.response?.status === 409) {
      applyCache(e.response.data)
      startCachePoll()
      ElMessage.info('预热已在进行')
      return
    }
    ElMessage.error(e?.response?.data?.error || e?.message || '启动预热失败')
  }
}

function onProvidersChanged() {
  void loadProviders(false)
}

onMounted(() => {
  void loadProviders(false)
  void refreshCache()
  window.addEventListener('forkai-providers-changed', onProvidersChanged)
})

onBeforeUnmount(() => {
  loadAbort?.abort()
  stopCachePoll()
  window.removeEventListener('forkai-providers-changed', onProvidersChanged)
})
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

.group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}

.group-head h3 {
  margin: 0;
  font-size: 18px;
  font-weight: 800;
}

.hint {
  margin: 4px 0 0;
  font-size: 14px;
  color: var(--hmi-muted);
}

.tag {
  font-size: 14px;
  font-weight: 700;
  color: var(--hmi-muted);
  padding: 4px 12px;
  border-radius: 999px;
  background: var(--hmi-surface-inset);
}

.err-banner {
  padding: 12px 14px;
  border-radius: 12px;
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
  font-size: 15px;
  font-weight: 700;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.sum-item {
  padding: 12px 14px;
  border-radius: 14px;
  background: var(--hmi-surface-inset);
  border: 1px solid var(--hmi-line);
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.lbl {
  font-size: 13px;
  font-weight: 700;
  color: var(--hmi-muted);
}

.val {
  font-size: 16px;
  font-weight: 800;
  color: var(--hmi-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.choice-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.choice-card {
  min-height: 70px;
  padding: 12px 16px;
  border-radius: 16px;
  border: 2px solid var(--hmi-line);
  background: var(--hmi-surface-2);
  color: var(--hmi-text);
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 6px;
  text-align: left;
  cursor: pointer;
  min-width: 0;
  box-shadow: var(--hmi-chamfer);
  transition: transform 90ms ease, border-color 140ms ease, box-shadow 140ms ease;
}

.choice-card:active:not(:disabled) {
  transform: scale(0.98);
}

.choice-card:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.choice-card.on {
  border-color: var(--hmi-accent);
  background: var(--hmi-accent-soft);
  box-shadow: 0 0 0 2px var(--hmi-accent-soft), var(--hmi-shadow);
}

.choice-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.choice-name {
  font-size: 17px;
  font-weight: 800;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.choice-id {
  font-size: 12px;
  color: var(--hmi-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lat {
  flex-shrink: 0;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 800;
}

.lat.ok {
  background: var(--hmi-ok-soft);
  color: var(--hmi-ok);
}

.lat.err {
  background: var(--hmi-danger-soft);
  color: var(--hmi-danger);
}

.policy-grid {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-top: 6px;
  border-top: 1px solid var(--hmi-line);
}

.policy-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}

.policy-meta {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
  flex: 1;
}

.field-label {
  font-size: 15px;
  font-weight: 700;
  color: var(--hmi-text);
}

.policy-desc {
  font-size: 13px;
  color: var(--hmi-muted);
}

.seg-group {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.seg-btn {
  min-height: 52px;
  min-width: 96px;
  padding: 0 18px;
  font-size: 16px;
}

.stepper {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}

.step-btn {
  min-height: 52px;
  min-width: 52px;
  padding: 0;
}

.step-val {
  min-width: 36px;
  text-align: center;
  font-size: 22px;
  font-weight: 800;
  color: var(--hmi-accent);
}

.sub-block {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.voice-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.voice-btn {
  min-height: 54px;
  padding: 0 14px;
  font-size: 16px;
}

.cache-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  padding-top: 8px;
  border-top: 1px solid var(--hmi-line);
}

.cache-actions {
  display: flex;
  gap: 10px;
  flex-shrink: 0;
}

.cache-actions .hmi-btn {
  min-height: 52px;
  padding: 0 18px;
  font-size: 16px;
}
</style>
