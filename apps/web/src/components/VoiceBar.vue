<template>
  <div class="voice-bar">
    <div class="row">
      <el-tag :type="session.iAmHolder ? 'success' : 'info'" size="small">
        {{ session.iAmHolder ? '现场点动已解锁' : '未持有点动权' }}
      </el-tag>
      <el-tag v-if="session.wakeArmed" type="warning" size="small">唤醒武装中</el-tag>
      <div class="utter">
        <span>{{ session.lastUtterance || '等待指令…' }}</span>
        <span v-if="session.lastTtsEngine" class="tts-engine">{{ session.lastTtsEngine }}</span>
      </div>
    </div>

    <div class="row actions">
      <el-button
        type="primary"
        class="ptt-btn"
        :class="{ holding: pttDown }"
        @mousedown.prevent="startPtt"
        @mouseup.prevent="endPtt"
        @mouseleave="endPtt"
        @touchstart.prevent="startPtt"
        @touchend.prevent="endPtt"
        @touchcancel.prevent="endPtt"
      >
        {{ pttDown ? '松开结束' : isMobile ? '按住说话' : '按住说话 (空格)' }}
      </el-button>
      <el-button type="danger" @click="onStop">停</el-button>
      <el-button @click="showText = !showText">{{ isMobile ? '文本' : '文本调试' }}</el-button>
      <el-button
        v-if="insecureHttp && tlsHttpsOrigin"
        type="warning"
        plain
        :loading="httpsChecking"
        @click="requestHttpsVoice"
      >
        {{ isMobile ? '启用语音' : '切到 HTTPS 开麦' }}
      </el-button>
      <el-popover placement="top" :width="isMobile ? 310 : 420" trigger="click">
        <template #reference>
          <el-button>{{ isMobile ? '模型' : '模型设置' }}</el-button>
        </template>
        <div class="model-pop">
          <el-select v-model="asrModel" class="model-select" placeholder="ASR" @visible-change="onAsrVisible" @change="onAsrChange">
            <el-option v-for="it in asrItems" :key="it.id" :label="optionLabel(it)" :value="it.id" />
          </el-select>
          <el-select v-model="ttsModel" class="model-select" placeholder="TTS" @change="onTtsChange">
            <el-option v-for="it in ttsItems" :key="it.id" :label="optionLabel(it)" :value="it.id" />
          </el-select>
          <el-select v-model="ttsVoice" class="voice-select" placeholder="音色" filterable @change="onTtsVoiceChange">
            <el-option v-for="it in ttsVoiceItems" :key="it.id" :label="it.name" :value="it.id" />
          </el-select>
          <el-select v-model="llmModel" class="model-select" placeholder="LLM" filterable @visible-change="onLlmVisible" @change="onLlmChange">
            <el-option v-for="it in llmItems" :key="it.id" :label="optionLabel(it)" :value="it.id" />
          </el-select>
          <el-switch v-model="nluRulesEnabled" size="small" inline-prompt active-text="规则" inactive-text="全LLM" @change="onNluRulesChange" />
          <el-switch v-model="llmThinkingEnabled" size="small" inline-prompt active-text="思考" inactive-text="直出" @change="onThinkingChange" />
          <span class="sub">最多</span>
          <el-input-number v-model="nluMaxIntents" :min="1" :max="8" size="small" controls-position="right" class="max-intents" @change="onMaxIntentsChange" />
          <el-button :loading="cacheBusy" @click="onClearCache">清缓存</el-button>
          <el-button type="success" :loading="prewarming" @click="onPrewarm">预热</el-button>
          <span class="sub">{{ cacheHint }}</span>
        </div>
      </el-popover>
    </div>

    <div v-if="showText" class="row">
      <el-input v-model="debugText" :placeholder="textPlaceholder" @keyup.enter="sendDebug" />
      <el-button type="primary" @click="sendDebug">发送</el-button>
    </div>

    <div v-if="pttDown" class="partial">{{ partialText || '聆听中…' }}</div>
    <div v-else-if="recognizing" class="partial">识别中…</div>

    <TlsGuideDialog
      v-model="tlsDialogOpen"
      :https-origin="tlsHttpsOrigin"
      :has-ca-cert="tlsHasCa"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useSessionStore } from '@/stores/session'
import {
  clearTtsCache,
  getPairToken,
  getTtsCache,
  getVoiceProviders,
  setVoiceProviders,
  startTtsPrewarm,
  voiceStop,
  type VoiceProviderItem
} from '@/api/http'
import { AudioWs, MicCapture, type AudioFinalMessage } from '@/api/audio'
import { getTlsStatus } from '@/api/console'
import TlsGuideDialog from '@/components/TlsGuideDialog.vue'
import { navigateToHttpsWithHandoff, probeHttps, resolveHttpsOrigin } from '@/utils/tls'

const session = useSessionStore()
const isMobile = ref(window.innerWidth < 768)
const pttDown = ref(false)
const showText = ref(window.innerWidth >= 768)
const debugText = ref('')
const recognizing = ref(false)
const partialText = ref('')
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
const insecureHttp = !window.isSecureContext
const tlsHttpsOrigin = ref('')
const tlsHasCa = ref(false)
const tlsDialogOpen = ref(false)
const httpsChecking = ref(false)
let cachePoll: number | null = null
const cacheHint = computed(() => {
  if (prewarming.value && prewarmTotal.value > 0) {
    return `预热 ${prewarmDone.value}/${prewarmTotal.value}`
  }
  if (prewarming.value) return '预热中…'
  return `缓存 ${cacheFiles.value} 条`
})
const textPlaceholder = computed(() => {
  if (pttDown.value) return '聆听中…'
  if (recognizing.value) return '识别中…'
  return '例如：前进 / 玖物，玖物 / 电量多少'
})

function showAsrInBox(text: string) {
  showText.value = true
  debugText.value = text
}

let capture: MicCapture | null = null
let audioWs: AudioWs | null = null
let micBroken = false
let ignoreChange = false
let loadSeq = 0
let loadAbort: AbortController | null = null
const PTT_TAIL_MS = 250
let pttGen = 0
let pttStreaming = false
let pttReady = false
let pttFinishing = false
let pttTailTimer: number | null = null
const pttPrebuf: ArrayBuffer[] = []

function clearPttTailTimer() {
  if (pttTailTimer !== null) {
    window.clearTimeout(pttTailTimer)
    pttTailTimer = null
  }
}

function notifyProviders() {
  window.dispatchEvent(new Event('forkai-providers-changed'))
}

function optionLabel(it: VoiceProviderItem) {
  if (it.latencyMs != null) return `${it.name}（${it.latencyMs}ms）`
  if (it.error) return `${it.name}（${it.error}）`
  return it.name
}

function shortName(id: string) {
  if (id.startsWith('company:')) return `${id.slice('company:'.length)}（公司中转）`
  return id.split('/').pop() || id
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

async function withIgnoreChange(fn: () => void) {
  ignoreChange = true
  try {
    fn()
    await nextTick()
  } finally {
    ignoreChange = false
  }
}

async function loadProviders(probe: boolean) {
  if (!getPairToken()) return
  // 打开下拉时若列表还是空的，先拉清单，避免把首屏请求 abort 成 “No data”
  if (probe && asrItems.value.length === 0) probe = false
  loadAbort?.abort()
  loadAbort = new AbortController()
  const seq = ++loadSeq
  const signal = loadAbort.signal
  try {
    const data = await getVoiceProviders(probe, signal)
    if (seq !== loadSeq) return
    await withIgnoreChange(() => {
      if (probe) {
        asrItems.value = ensureSelected(mergeLatencies(asrItems.value, data.asr.items || []), asrModel.value)
        ttsItems.value = ensureSelected(data.tts?.items || ttsItems.value, ttsModel.value)
        ttsVoiceItems.value = ensureSelected(data.ttsVoice?.items || ttsVoiceItems.value, ttsVoice.value)
        // LLM 测速后直接采用后端按实测延迟升序排好的列表（延迟低的自动排最前）
        llmItems.value = ensureSelected(data.llm.items || llmItems.value, llmModel.value)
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
    })
  } catch (e: any) {
    if (seq !== loadSeq || signal.aborted || e?.code === 'ERR_CANCELED' || e?.name === 'CanceledError') return
    ElMessage.warning(e?.message || (probe ? '延迟探测失败' : '无法加载模型列表'))
  }
}

function onAsrVisible(open: boolean) {
  if (open) void loadProviders(true)
}

function onLlmVisible(open: boolean) {
  if (open) void loadProviders(true)
}

async function onAsrChange(id: string) {
  if (ignoreChange || !id) return
  try {
    await setVoiceProviders({ asrModel: id })
    notifyProviders()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存 ASR 失败')
  }
}

async function onTtsChange(id: string) {
  if (ignoreChange || !id) return
  try {
    const res = await setVoiceProviders({ ttsModel: id })
    if (res.ttsVoice) ttsVoice.value = res.ttsVoice
    notifyProviders()
    await loadProviders(false)
  } catch (e: any) {
    ElMessage.error(e?.message || '保存 TTS 失败')
  }
}

async function onTtsVoiceChange(id: string) {
  if (ignoreChange || !id) return
  try {
    await setVoiceProviders({ ttsVoice: id })
    notifyProviders()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存音色失败')
  }
}

async function onLlmChange(id: string) {
  if (ignoreChange || !id) return
  try {
    await setVoiceProviders({ llmModel: id })
    notifyProviders()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存 LLM 失败')
  }
}

async function onNluRulesChange(on: boolean | string | number) {
  if (ignoreChange) return
  try {
    await setVoiceProviders({ nluRulesEnabled: Boolean(on) })
    notifyProviders()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存规则快路径失败')
  }
}

async function onThinkingChange(on: boolean | string | number) {
  if (ignoreChange) return
  try {
    await setVoiceProviders({ llmThinkingEnabled: Boolean(on) })
    notifyProviders()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存思考模式失败')
  }
}

async function onMaxIntentsChange(n: number | undefined) {
  if (ignoreChange || n == null) return
  try {
    await setVoiceProviders({ nluMaxIntents: n })
    notifyProviders()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存意图条数失败')
  }
}

function onMicPcm(pcm: ArrayBuffer) {
  if (pttStreaming && audioWs) {
    audioWs.sendPcm(pcm)
    return
  }
  if (pttDown.value || pttFinishing) pttPrebuf.push(pcm)
}

function flushPttPrebufToWs() {
  if (audioWs) {
    for (const chunk of pttPrebuf) audioWs.sendPcm(chunk)
  }
  pttPrebuf.length = 0
}

function insecureMicTip(): string {
  if (tlsHttpsOrigin.value) {
    return `当前为 HTTP 非安全地址无法开麦，请点击「切到 HTTPS 开麦」或访问 ${tlsHttpsOrigin.value}`
  }
  return '当前为 HTTP 非安全地址，浏览器已禁用麦克风，请改用 HTTPS 访问或使用文本调试'
}

async function requestHttpsVoice() {
  if (!tlsHttpsOrigin.value || httpsChecking.value || tlsDialogOpen.value) return
  httpsChecking.value = true
  try {
    const trusted = await probeHttps(tlsHttpsOrigin.value, 1500)
    if (trusted) {
      await navigateToHttpsWithHandoff(tlsHttpsOrigin.value, true)
      return
    }
    tlsDialogOpen.value = true
  } finally {
    httpsChecking.value = false
  }
}

async function ensureMic(silent = false): Promise<boolean> {
  if (micBroken) return false
  if (insecureHttp || !navigator.mediaDevices?.getUserMedia) {
    if (!silent) ElMessage.warning(insecureMicTip())
    micBroken = true
    showText.value = true
    return false
  }
  if (!capture) capture = new MicCapture()
  capture.setHandler(onMicPcm)
  if (capture.running) return true
  try {
    await capture.start(onMicPcm)
    return true
  } catch {
    if (!silent) ElMessage.warning('无法开麦（无权限或无设备），已回退文本输入')
    micBroken = true
    showText.value = true
    capture.stop()
    capture = null
    return false
  }
}

function onFinal(msg: AudioFinalMessage, ws: AudioWs) {
  recognizing.value = false
  partialText.value = ''
  pttStreaming = false
  if (msg.errorCode === 'asr_empty') {
    if (audioWs === ws) {
      ws.close()
      audioWs = null
    }
    return
  }
  if (msg.text) {
    showAsrInBox(msg.text)
    session.pushLog(`我说: ${msg.text}`)
  }
  if (msg.utterance) session.lastUtterance = msg.utterance
  if (msg.intent?.name) session.lastIntent = msg.intent.name
  if (audioWs === ws) {
    ws.close()
    audioWs = null
  }
}

async function connectAudioWs(): Promise<boolean> {
  const ws = new AudioWs(
    (t) => {
      partialText.value = t
      if (t) showAsrInBox(t)
    },
    (msg) => onFinal(msg, ws),
    () => {
      if (audioWs === ws) recognizing.value = false
    }
  )
  audioWs = ws
  try {
    await ws.connect(getPairToken(), 'ptt')
    return audioWs === ws
  } catch (e: any) {
    ElMessage.warning(`语音通道不可用：${e?.message || e}，请用文本调试`)
    if (audioWs === ws) audioWs = null
    return false
  }
}

function finishPttUtterance() {
  if (pttFinishing) return
  pttFinishing = true
  pttReady = false
  session.listening = false
  const ws = audioWs
  if (!ws) {
    pttStreaming = false
    return
  }
  const gen = pttGen
  recognizing.value = true
  // 松手后继续保留 250ms 尾音收音，再异步 flush AudioWorklet 最后一帧，避免末尾数字/汉字被截断
  pttStreaming = true
  clearPttTailTimer()
  pttTailTimer = window.setTimeout(() => {
    pttTailTimer = null
    void (async () => {
      if (gen !== pttGen || audioWs !== ws) return
      if (capture) await capture.flushAsync()
      if (gen !== pttGen || audioWs !== ws) return
      flushPttPrebufToWs()
      pttStreaming = false
      ws.end()
      setTimeout(() => {
        if (audioWs === ws && recognizing.value) {
          recognizing.value = false
          ws.close()
          if (audioWs === ws) audioWs = null
        }
      }, 20000)
    })()
  }, PTT_TAIL_MS)
}

function closeAudioWs() {
  if (audioWs) {
    audioWs.close()
    audioWs = null
  }
}

async function startPtt() {
  if (pttDown.value) return
  if (insecureHttp) {
    if (tlsHttpsOrigin.value) {
      void requestHttpsVoice()
    } else {
      ElMessage.info(insecureMicTip())
    }
    return
  }
  if (micBroken) {
    ElMessage.info('麦克风不可用，请用文本调试')
    return
  }
  const gen = ++pttGen
  clearPttTailTimer()
  closeAudioWs()
  recognizing.value = false
  pttFinishing = false
  pttReady = false
  pttStreaming = false
  pttPrebuf.length = 0
  pttDown.value = true
  session.listening = true
  partialText.value = ''
  debugText.value = ''
  showText.value = true
  const [micOk, wsOk] = await Promise.all([ensureMic(), connectAudioWs()])
  if (gen !== pttGen) return
  if (!micOk || !wsOk) {
    pttDown.value = false
    session.listening = false
    pttPrebuf.length = 0
    closeAudioWs()
    return
  }
  flushPttPrebufToWs()
  pttReady = true
  if (!pttDown.value) {
    finishPttUtterance()
    return
  }
  pttStreaming = true
}

async function endPtt() {
  if (!pttDown.value) return
  pttDown.value = false
  session.listening = false
  if (pttReady) finishPttUtterance()
}

async function sendDebug() {
  const text = debugText.value.trim()
  if (!text) return
  try {
    await session.sendText(text, 'ptt')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.error || e?.message || '发送失败')
  }
}

async function onStop() {
  try {
    await voiceStop()
  } catch (e: any) {
    ElMessage.error(e?.message || '停失败')
  }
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
    /* 未配对时忽略 */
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

function isTypingTarget(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false
  const tag = el.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true
  if (el.isContentEditable) return true
  if (el.closest('input, textarea, select, [contenteditable="true"], .el-input, .el-select, .el-textarea')) {
    return true
  }
  return false
}

function isSpaceKey(e: KeyboardEvent): boolean {
  return e.code === 'Space' || e.key === ' '
}

function onSpaceDown(e: KeyboardEvent) {
  if (!isSpaceKey(e) || e.repeat) return
  if (isTypingTarget(e.target)) return
  e.preventDefault()
  void startPtt()
}

function onSpaceUp(e: KeyboardEvent) {
  if (!isSpaceKey(e)) return
  if (isTypingTarget(e.target)) return
  e.preventDefault()
  void endPtt()
}

function onWindowBlur() {
  void endPtt()
}

function onResize() {
  isMobile.value = window.innerWidth < 768
}

function onProvidersChanged() {
  void loadProviders(false)
}

onMounted(() => {
  void loadProviders(false)
  void refreshCache()
  if (insecureHttp) {
    void getTlsStatus()
      .then((st) => {
        if (st.active && st.port) tlsHttpsOrigin.value = resolveHttpsOrigin(st.port)
        tlsHasCa.value = Boolean(st.hasCaCert)
      })
      .catch(() => {})
  }
  if (getPairToken() && !insecureHttp) void ensureMic(false)
  window.addEventListener('forkai-providers-changed', onProvidersChanged)
  window.addEventListener('resize', onResize)
  window.addEventListener('keydown', onSpaceDown)
  window.addEventListener('keyup', onSpaceUp)
  window.addEventListener('blur', onWindowBlur)
})

onBeforeUnmount(() => {
  pttGen += 1
  clearPttTailTimer()
  loadAbort?.abort()
  stopCachePoll()
  window.removeEventListener('forkai-providers-changed', onProvidersChanged)
  window.removeEventListener('resize', onResize)
  window.removeEventListener('keydown', onSpaceDown)
  window.removeEventListener('keyup', onSpaceUp)
  window.removeEventListener('blur', onWindowBlur)
  if (capture) {
    capture.stop()
    capture = null
  }
  if (audioWs) {
    audioWs.close()
    audioWs = null
  }
})
</script>

<style scoped>
.voice-bar { display: flex; flex-direction: column; gap: 8px; height: 100%; }
.row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.actions .ptt-btn {
  touch-action: none;
  user-select: none;
  -webkit-user-select: none;
  -webkit-touch-callout: none;
}
.actions .holding { box-shadow: 0 0 12px rgba(182, 255, 59, 0.45); }
.model-pop { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.model-select { width: 180px; }
.voice-select { width: 120px; }
.max-intents { width: 110px; }
.sub { color: var(--hud-muted); font-size: 12px; }
.partial { font-size: 14px; color: var(--hud-info); min-height: 20px; font-family: var(--hud-mono); }
.utter {
  font-size: 16px;
  font-weight: 600;
  color: var(--hud-text);
  min-height: 24px;
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
}
.tts-engine { font-size: 12px; font-weight: 500; color: var(--hud-muted); }
@media (max-width: 767px) {
  .voice-bar { gap: 6px; height: auto; }
  .row { gap: 6px; flex-wrap: nowrap; }
  .row.actions { flex-wrap: wrap; }
  .row.actions .el-button { margin-left: 0; }
  .actions .ptt-btn { flex: 1 1 120px; min-height: 38px; }
  .utter {
    font-size: 13px;
    min-height: 20px;
    flex: 1;
    min-width: 0;
    flex-wrap: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .utter > span:first-child {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tts-engine { display: none; }
}
</style>
