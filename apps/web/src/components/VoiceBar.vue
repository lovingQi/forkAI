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
      <el-button data-testid="web-model-settings-btn" @click="modelDialogOpen = true">
        {{ isMobile ? '模型' : '模型设置' }}
      </el-button>
      <el-button
        data-testid="web-help-btn"
        :type="helpCardActive ? 'info' : undefined"
        plain
        @click="toggleHelpCard"
      >
        {{ isMobile ? '帮助' : '使用帮助' }}
      </el-button>
    </div>

    <div v-if="showText" class="row">
      <el-input v-model="debugText" :placeholder="textPlaceholder" @keyup.enter="sendDebug" />
      <el-button type="primary" @click="sendDebug">发送</el-button>
    </div>

    <div v-if="pttDown" class="partial">{{ partialText || '聆听中…' }}</div>
    <div v-else-if="recognizing" class="partial">识别中…</div>

    <ModelSettingsDialog v-model="modelDialogOpen" />

    <HelpGuideCard />

    <TlsGuideDialog
      v-model="tlsDialogOpen"
      :https-origin="tlsHttpsOrigin"
      :has-ca-cert="tlsHasCa"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useSessionStore } from '@/stores/session'
import { getPairToken, voiceStop } from '@/api/http'
import { AudioWs, MicCapture, type AudioFinalMessage } from '@/api/audio'
import { getTlsStatus } from '@/api/console'
import ModelSettingsDialog from '@/components/ModelSettingsDialog.vue'
import HelpGuideCard from '@/components/HelpGuideCard.vue'
import TlsGuideDialog from '@/components/TlsGuideDialog.vue'
import { navigateToHttpsWithHandoff, probeHttps, resolveHttpsOrigin } from '@/utils/tls'

const session = useSessionStore()
const isMobile = ref(window.innerWidth < 768)
const pttDown = ref(false)
const showText = ref(window.innerWidth >= 768)
const debugText = ref('')
const recognizing = ref(false)
const partialText = ref('')
const modelDialogOpen = ref(false)
const insecureHttp = !window.isSecureContext
const tlsHttpsOrigin = ref('')
const tlsHasCa = ref(false)
const tlsDialogOpen = ref(false)
const httpsChecking = ref(false)
const helpCardActive = computed(() => Boolean(session.activeHelpGuide || session.helpCatalogOpen))

function toggleHelpCard() {
  if (helpCardActive.value) {
    session.dismissHelpGuide()
    return
  }
  session.helpCatalogOpen = true
  void session.loadHelpCatalog()
}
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
  if (modelDialogOpen.value || tlsDialogOpen.value) return
  if (isTypingTarget(e.target)) return
  e.preventDefault()
  void startPtt()
}

function onSpaceUp(e: KeyboardEvent) {
  if (!isSpaceKey(e)) return
  if (modelDialogOpen.value || tlsDialogOpen.value) return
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

function onOpenModelSettings() {
  modelDialogOpen.value = true
}

onMounted(() => {
  if (insecureHttp) {
    void getTlsStatus()
      .then((st) => {
        if (st.active && st.port) tlsHttpsOrigin.value = resolveHttpsOrigin(st.port)
        tlsHasCa.value = Boolean(st.hasCaCert)
      })
      .catch(() => {})
  }
  if (getPairToken() && !insecureHttp) void ensureMic(false)
  window.addEventListener('forkai-open-model-settings', onOpenModelSettings)
  window.addEventListener('resize', onResize)
  window.addEventListener('keydown', onSpaceDown)
  window.addEventListener('keyup', onSpaceUp)
  window.addEventListener('blur', onWindowBlur)
})

onBeforeUnmount(() => {
  pttGen += 1
  clearPttTailTimer()
  window.removeEventListener('forkai-open-model-settings', onOpenModelSettings)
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
.actions .holding { box-shadow: 0 0 12px var(--hud-accent-glow, rgba(182, 255, 59, 0.45)); }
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
