<template>
  <el-dialog
    :model-value="modelValue"
    title="语音模型与延迟测速"
    width="min(860px, 94vw)"
    align-center
    append-to-body
    class="hud-model-dialog"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template #header>
      <div class="dlg-head">
        <div class="dlg-title-group">
          <span class="dlg-kicker">COMPUTE · VOICE MODELS</span>
          <h3 class="dlg-title">语音模型配置与延迟测速</h3>
        </div>
        <div class="dlg-head-actions">
          <span v-if="lastProbeAt" class="probe-time">上次测速 {{ lastProbeAt }}</span>
          <el-button
            type="primary"
            size="small"
            data-testid="web-models-probe"
            :loading="probing"
            :disabled="loading"
            @click="probeModels"
          >
            {{ probing ? '测速中…' : '测速探测' }}
          </el-button>
        </div>
      </div>
    </template>

    <div class="dlg-body" data-testid="web-models-dialog">
      <div v-if="loadError" class="err-banner">{{ loadError }}</div>

      <!-- 1. 总览摘要 -->
      <section class="summary-grid">
        <div class="sum-card">
          <div class="sum-head">
            <span class="sum-k">ASR · 语音识别</span>
            <span v-if="currentLatency(asrItems, asrModel) != null" class="lat" :class="latClass(currentLatency(asrItems, asrModel))">
              {{ currentLatency(asrItems, asrModel) }}ms
            </span>
          </div>
          <div class="sum-val" :title="asrModel">{{ currentLabel(asrItems, asrModel) }}</div>
        </div>
        <div class="sum-card">
          <div class="sum-head">
            <span class="sum-k">LLM · 意图理解</span>
            <span v-if="currentLatency(llmItems, llmModel) != null" class="lat" :class="latClass(currentLatency(llmItems, llmModel))">
              {{ currentLatency(llmItems, llmModel) }}ms
            </span>
          </div>
          <div class="sum-val" :title="llmModel">{{ currentLabel(llmItems, llmModel) }}</div>
        </div>
        <div class="sum-card">
          <div class="sum-head">
            <span class="sum-k">TTS · 语音合成</span>
            <span class="sum-tag">{{ cacheHint }}</span>
          </div>
          <div class="sum-val" :title="ttsModel">{{ currentLabel(ttsItems, ttsModel) }}</div>
        </div>
        <div class="sum-card">
          <div class="sum-head">
            <span class="sum-k">VOICE · 播报音色</span>
            <span class="sum-tag">{{ nluRulesEnabled ? '规则开' : '全LLM' }} · {{ llmThinkingEnabled ? '思考开' : '直出' }}</span>
          </div>
          <div class="sum-val">{{ currentLabel(ttsVoiceItems, ttsVoice) }}</div>
        </div>
      </section>

      <!-- 2. ASR 识别模型 -->
      <section class="sec" data-testid="web-models-asr">
        <div class="sec-head">
          <div class="sec-title">
            <h4>语音识别（ASR）</h4>
            <span class="sec-cnt">{{ asrItems.length }} 个可选</span>
          </div>
          <span class="sec-tip">点击即切换并同步全车</span>
        </div>
        <div class="card-grid">
          <button
            v-for="it in asrItems"
            :key="it.id"
            type="button"
            class="m-card"
            :class="{ on: asrModel === it.id, failed: !!it.error && it.latencyMs == null }"
            :disabled="saving"
            @click="selectAsr(it.id)"
          >
            <div class="m-top">
              <strong class="m-name" :title="it.name">{{ it.name }}</strong>
              <span v-if="fastestAsrId === it.id" class="best-pill">最快</span>
              <span v-if="it.latencyMs != null" class="lat" :class="latClass(it.latencyMs)">
                {{ it.latencyMs }}ms
              </span>
              <span v-else-if="it.error" class="lat err" :title="it.error">{{ it.error }}</span>
              <span v-else class="lat idle">未测速</span>
            </div>
            <div class="m-id" :title="it.id">{{ shortName(it.id) }}</div>
          </button>
        </div>
      </section>

      <!-- 3. LLM 大模型与解析策略 -->
      <section class="sec" data-testid="web-models-llm">
        <div class="sec-head">
          <div class="sec-title">
            <h4>大模型理解（LLM）</h4>
            <span class="sec-cnt">
              {{ filteredLlmItems.length }} / {{ llmItems.length }}
            </span>
          </div>
          <div class="llm-tools">
            <el-input
              v-model="llmKeyword"
              size="small"
              clearable
              placeholder="筛选模型名 / ID..."
              class="llm-search"
            />
            <el-checkbox v-if="hasLlmProbeResult" v-model="hideFailedLlm" size="small">
              仅看可用
            </el-checkbox>
          </div>
        </div>

        <div class="card-grid llm-grid">
          <button
            v-for="it in filteredLlmItems"
            :key="it.id"
            type="button"
            class="m-card"
            :class="{ on: llmModel === it.id, failed: !!it.error && it.latencyMs == null }"
            :disabled="saving"
            @click="selectLlm(it.id)"
          >
            <div class="m-top">
              <strong class="m-name" :title="it.name">{{ it.name }}</strong>
              <span v-if="fastestLlmId === it.id" class="best-pill">最快</span>
              <span v-if="it.latencyMs != null" class="lat" :class="latClass(it.latencyMs)">
                {{ it.latencyMs }}ms
              </span>
              <span v-else-if="it.error" class="lat err" :title="it.error">{{ it.error }}</span>
              <span v-else class="lat idle">未测速</span>
            </div>
            <div class="m-id" :title="it.id">{{ shortName(it.id) }}</div>
          </button>
          <div v-if="!filteredLlmItems.length" class="empty-tip">
            无匹配模型，请清空筛选条件
          </div>
        </div>

        <div class="policy-list">
          <div class="policy-row">
            <div class="policy-meta">
              <span class="p-label">规则快路径</span>
              <span class="p-desc">简单单句本地规则秒级命中，关闭后非急停句全交由 LLM</span>
            </div>
            <div class="seg-group">
              <button
                type="button"
                class="seg-btn"
                data-testid="web-rules-on"
                :class="{ on: nluRulesEnabled }"
                :disabled="saving"
                @click="toggleRules(true)"
              >
                开启
              </button>
              <button
                type="button"
                class="seg-btn"
                data-testid="web-rules-off"
                :class="{ on: !nluRulesEnabled }"
                :disabled="saving"
                @click="toggleRules(false)"
              >
                全 LLM
              </button>
            </div>
          </div>

          <div class="policy-row">
            <div class="policy-meta">
              <span class="p-label">LLM 思考模式</span>
              <span class="p-desc">直出响应最快；开启思考增加推理耗时，适合复杂复合句</span>
            </div>
            <div class="seg-group">
              <button
                type="button"
                class="seg-btn"
                data-testid="web-thinking-off"
                :class="{ on: !llmThinkingEnabled }"
                :disabled="saving"
                @click="toggleThinking(false)"
              >
                直出
              </button>
              <button
                type="button"
                class="seg-btn"
                data-testid="web-thinking-on"
                :class="{ on: llmThinkingEnabled }"
                :disabled="saving"
                @click="toggleThinking(true)"
              >
                思考
              </button>
            </div>
          </div>

          <div class="policy-row">
            <div class="policy-meta">
              <span class="p-label">单句最多拆解意图数</span>
              <span class="p-desc">限制单次复合语音指令最多拆分的步骤数（1 ~ 8）</span>
            </div>
            <el-input-number
              v-model="nluMaxIntents"
              :min="1"
              :max="8"
              size="small"
              controls-position="right"
              class="max-intents"
              :disabled="saving"
              @change="onMaxIntentsChange"
            />
          </div>
        </div>
      </section>

      <!-- 4. TTS 合成引擎、音色与缓存 -->
      <section class="sec" data-testid="web-models-tts">
        <div class="sec-head">
          <div class="sec-title">
            <h4>语音合成（TTS）与缓存</h4>
            <span class="sec-cnt">{{ cacheHint }}</span>
          </div>
        </div>

        <div class="sub-label">合成引擎</div>
        <div class="card-grid">
          <button
            v-for="it in ttsItems"
            :key="it.id"
            type="button"
            class="m-card"
            :class="{ on: ttsModel === it.id }"
            :disabled="saving"
            @click="selectTts(it.id)"
          >
            <div class="m-top">
              <strong class="m-name">{{ it.name }}</strong>
            </div>
            <div class="m-id">{{ shortName(it.id) }}</div>
          </button>
        </div>

        <template v-if="ttsVoiceItems.length">
          <div class="sub-label">播报音色</div>
          <div class="voice-grid">
            <button
              v-for="it in ttsVoiceItems"
              :key="it.id"
              type="button"
              class="voice-pill"
              :class="{ on: ttsVoice === it.id }"
              :disabled="saving"
              @click="selectVoice(it.id)"
            >
              {{ it.name }}
            </button>
          </div>
        </template>

        <div class="cache-bar">
          <div class="cache-info">
            <span class="p-desc">预热会提前缓存常用播报短语，降低现场播报延迟</span>
            <el-progress
              v-if="prewarming && prewarmTotal > 0"
              :percentage="prewarmPercent"
              :stroke-width="6"
              class="prewarm-prog"
            />
          </div>
          <div class="cache-ops">
            <el-button
              size="small"
              data-testid="web-tts-clear"
              :loading="cacheBusy"
              @click="onClearCache"
            >
              清理缓存
            </el-button>
            <el-button
              size="small"
              type="success"
              data-testid="web-tts-prewarm"
              :loading="prewarming"
              @click="onPrewarm"
            >
              {{ prewarming ? cacheHint : '预热当前音色' }}
            </el-button>
          </div>
        </div>
      </section>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  clearTtsCache,
  getPairToken,
  getTtsCache,
  getVoiceProviders,
  setVoiceProviders,
  startTtsPrewarm,
  type VoiceProviderItem
} from '@/api/http'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void }>()

const loading = ref(false)
const probing = ref(false)
const saving = ref(false)
const loadError = ref('')
const lastProbeAt = ref('')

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

const llmKeyword = ref('')
const hideFailedLlm = ref(false)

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

const prewarmPercent = computed(() => {
  if (prewarmTotal.value <= 0) return 0
  return Math.min(100, Math.round((prewarmDone.value / prewarmTotal.value) * 100))
})

const hasLlmProbeResult = computed(() =>
  llmItems.value.some((it) => it.latencyMs != null || !!it.error)
)

const fastestAsrId = computed(() => {
  let best: VoiceProviderItem | null = null
  for (const it of asrItems.value) {
    if (it.latencyMs != null && !it.error) {
      if (!best || it.latencyMs < (best.latencyMs ?? Infinity)) best = it
    }
  }
  return best?.id || ''
})

const fastestLlmId = computed(() => {
  let best: VoiceProviderItem | null = null
  for (const it of llmItems.value) {
    if (it.latencyMs != null && !it.error) {
      if (!best || it.latencyMs < (best.latencyMs ?? Infinity)) best = it
    }
  }
  return best?.id || ''
})

const filteredLlmItems = computed(() => {
  const kw = llmKeyword.value.trim().toLowerCase()
  return llmItems.value.filter((it) => {
    if (hideFailedLlm.value && it.error && it.latencyMs == null && it.id !== llmModel.value) {
      return false
    }
    if (!kw) return true
    return it.name.toLowerCase().includes(kw) || it.id.toLowerCase().includes(kw)
  })
})

function shortName(id: string) {
  if (id.startsWith('company:')) return `${id.slice('company:'.length)}（公司中转）`
  return id.split('/').pop() || id
}

function currentLabel(items: VoiceProviderItem[], selected: string) {
  const hit = items.find((it) => it.id === selected)
  return hit?.name || (selected ? shortName(selected) : '—')
}

function currentLatency(items: VoiceProviderItem[], selected: string): number | null {
  const hit = items.find((it) => it.id === selected)
  return hit?.latencyMs ?? null
}

function latClass(ms: number | null) {
  if (ms == null) return 'idle'
  if (ms < 800) return 'fast'
  if (ms < 2000) return 'mid'
  return 'slow'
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
    byId.set(
      it.id,
      prev ? { ...prev, name: it.name || prev.name, latencyMs: it.latencyMs, error: it.error } : { ...it }
    )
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

function preserveExistingLatencies(
  current: VoiceProviderItem[],
  incoming: VoiceProviderItem[]
): VoiceProviderItem[] {
  const prevById = new Map(current.map((it) => [it.id, it]))
  return incoming.map((it) => {
    if (it.latencyMs != null || it.error) return it
    const prev = prevById.get(it.id)
    if (!prev) return it
    return { ...it, latencyMs: prev.latencyMs, error: prev.error }
  })
}

function formatNowTime() {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

function notifyProviders() {
  window.dispatchEvent(new Event('forkai-providers-changed'))
}

async function loadProviders(probe: boolean) {
  if (!getPairToken()) return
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
      // LLM 测速后直接采用后端按实测延迟升序排好的列表
      llmItems.value = ensureSelected(data.llm.items || llmItems.value, llmModel.value)
      lastProbeAt.value = formatNowTime()
      ElMessage.success('模型延迟探测完成，已按延迟从低到高排序')
    } else {
      asrItems.value = ensureSelected(
        preserveExistingLatencies(asrItems.value, data.asr.items || []),
        data.asr.selected || asrModel.value
      )
      ttsItems.value = ensureSelected(data.tts?.items || [], data.tts?.selected || ttsModel.value)
      ttsVoiceItems.value = ensureSelected(
        data.ttsVoice?.items || [],
        data.ttsVoice?.selected || ttsVoice.value
      )
      llmItems.value = ensureSelected(
        preserveExistingLatencies(llmItems.value, data.llm.items || []),
        data.llm.selected || llmModel.value
      )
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
    const msg = e?.response?.data?.error || e?.message || (probe ? '延迟探测失败' : '无法加载模型列表')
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

function onMaxIntentsChange(n: number | undefined) {
  if (n == null) return
  const clamped = Math.max(1, Math.min(8, Math.round(n)))
  void applyPatch({ nluMaxIntents: clamped }, `单句最多拆解意图数已设为 ${clamped}`)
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
  if (!getPairToken()) return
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
  if (props.modelValue) void loadProviders(false)
}

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      void loadProviders(false)
      void refreshCache()
    } else {
      stopCachePoll()
    }
  }
)

onMounted(() => {
  window.addEventListener('forkai-providers-changed', onProvidersChanged)
})

onBeforeUnmount(() => {
  loadAbort?.abort()
  stopCachePoll()
  window.removeEventListener('forkai-providers-changed', onProvidersChanged)
})
</script>

<style scoped>
.dlg-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-right: 24px;
  flex-wrap: wrap;
}
.dlg-title-group {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.dlg-kicker {
  font-family: var(--hud-mono);
  font-size: 11px;
  letter-spacing: 0.1em;
  color: var(--hud-accent);
}
.dlg-title {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  color: var(--hud-text);
}
.dlg-head-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.probe-time {
  font-family: var(--hud-mono);
  font-size: 11px;
  color: var(--hud-muted);
}

.dlg-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  max-height: 74vh;
  overflow-y: auto;
  padding-right: 4px;
}

.err-banner {
  padding: 8px 12px;
  border: 1px solid rgba(255, 77, 79, 0.55);
  background: rgba(255, 77, 79, 0.12);
  color: #ff8587;
  font-size: 13px;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}
.sum-card {
  border: 1px solid var(--hud-line);
  background: rgba(8, 14, 10, 0.65);
  padding: 8px 10px;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.sum-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.sum-k {
  font-family: var(--hud-mono);
  font-size: 10px;
  color: var(--hud-muted);
  letter-spacing: 0.06em;
}
.sum-tag {
  font-family: var(--hud-mono);
  font-size: 10px;
  color: var(--hud-info);
  white-space: nowrap;
}
.sum-val {
  font-size: 13px;
  font-weight: 700;
  color: var(--hud-text);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.sec {
  border: 1px solid var(--hud-line);
  background: rgba(6, 11, 8, 0.55);
  padding: 12px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}
.sec-title {
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.sec-title h4 {
  margin: 0;
  font-size: 14px;
  font-weight: 700;
  color: var(--hud-text);
}
.sec-cnt {
  font-family: var(--hud-mono);
  font-size: 11px;
  color: var(--hud-accent);
}
.sec-tip {
  font-size: 12px;
  color: var(--hud-muted);
}

.llm-tools {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.llm-search {
  width: 210px;
}

.card-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.llm-grid {
  max-height: 224px;
  overflow-y: auto;
  padding-right: 2px;
}

.m-card {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 9px 11px;
  border: 1px solid var(--hud-line);
  background: rgba(14, 22, 17, 0.72);
  color: var(--hud-text);
  text-align: left;
  cursor: pointer;
  min-width: 0;
  transition: border-color 0.15s ease, background 0.15s ease, box-shadow 0.15s ease;
}
.m-card:hover:not(:disabled) {
  border-color: var(--hud-line-strong);
  background: rgba(20, 32, 24, 0.88);
}
.m-card.on {
  border-color: var(--hud-accent);
  background: rgba(182, 255, 59, 0.1);
  box-shadow: inset 0 0 0 1px rgba(182, 255, 59, 0.3);
}
.m-card.failed:not(.on) {
  opacity: 0.72;
}
.m-card:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.m-top {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.m-name {
  font-size: 13px;
  font-weight: 700;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  flex: 1;
  min-width: 0;
}
.m-id {
  font-family: var(--hud-mono);
  font-size: 11px;
  color: var(--hud-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.best-pill {
  flex-shrink: 0;
  font-size: 10px;
  font-weight: 700;
  padding: 1px 5px;
  border: 1px solid rgba(182, 255, 59, 0.55);
  color: var(--hud-accent);
  background: rgba(182, 255, 59, 0.12);
}

.lat {
  flex-shrink: 0;
  font-family: var(--hud-mono);
  font-size: 11px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 2px;
  max-width: 140px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.lat.fast {
  background: rgba(126, 231, 135, 0.16);
  color: #7ee787;
}
.lat.mid {
  background: rgba(255, 197, 61, 0.16);
  color: #ffc53d;
}
.lat.slow {
  background: rgba(255, 159, 67, 0.18);
  color: #ff9f43;
}
.lat.err {
  background: rgba(255, 77, 79, 0.16);
  color: #ff6b6d;
}
.lat.idle {
  background: rgba(127, 143, 132, 0.15);
  color: var(--hud-muted);
  font-weight: 500;
}

.empty-tip {
  grid-column: 1 / -1;
  padding: 14px;
  text-align: center;
  color: var(--hud-muted);
  font-size: 12px;
}

.policy-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--hud-line);
}
.policy-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.policy-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1;
}
.p-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--hud-text);
}
.p-desc {
  font-size: 12px;
  color: var(--hud-muted);
}

.seg-group {
  display: inline-flex;
  border: 1px solid var(--hud-line);
  background: rgba(10, 16, 12, 0.8);
}
.seg-btn {
  border: 0;
  background: transparent;
  color: var(--hud-muted);
  font-size: 12px;
  font-weight: 600;
  padding: 5px 14px;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease;
}
.seg-btn.on {
  background: rgba(182, 255, 59, 0.18);
  color: var(--hud-accent);
}
.seg-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
.max-intents {
  width: 100px;
}

.sub-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--hud-muted);
}

.voice-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.voice-pill {
  padding: 5px 12px;
  border: 1px solid var(--hud-line);
  background: rgba(14, 22, 17, 0.72);
  color: var(--hud-text);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.voice-pill:hover:not(:disabled) {
  border-color: var(--hud-line-strong);
}
.voice-pill.on {
  border-color: var(--hud-accent);
  background: rgba(182, 255, 59, 0.14);
  color: var(--hud-accent);
}
.voice-pill:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.cache-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding-top: 8px;
  border-top: 1px solid var(--hud-line);
}
.cache-info {
  display: flex;
  flex-direction: column;
  gap: 6px;
  flex: 1;
  min-width: 180px;
}
.prewarm-prog {
  max-width: 260px;
}
.cache-ops {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

@media (max-width: 767px) {
  .summary-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .card-grid {
    grid-template-columns: 1fr;
  }
  .llm-search {
    width: 100%;
  }
}
</style>
