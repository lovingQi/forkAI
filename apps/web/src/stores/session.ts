import { defineStore } from 'pinia'
import {
  clearPairSession,
  confirmPair,
  endSite,
  getClientId,
  getHelpCatalog,
  getPairPending,
  getPairToken,
  getSite,
  type HelpGuide,
  type HelpTopicItem,
  setPairSession,
  startPair,
  unlockSite,
  voiceText
} from '@/api/http'
import { EventWs } from '@/api/ws'
import { joinByTicket, pairLocal } from '@/api/console'
import { useConsoleStore } from '@/stores/console'
import { useHmiStore } from '@/hmi/stores/hmi'
import { useRobotStore } from '@/stores/robot'
import { useTraceStore } from '@/stores/trace'
import { ackFlowFailure, getEngineStatus, type EngineStatus } from '@/api/flows'
import type { FlowFailure } from '@/utils/faults'
import { ElMessage } from 'element-plus'

const DISMISSED_FAILURE_KEY = 'forkai_dismissed_failure_key'

function failureFingerprint(f: FlowFailure | null | undefined): string {
  if (!f) return ''
  return `${f.flowId || ''}:${f.nodeId || ''}:${f.code || ''}:${f.occurredAt || 0}`
}

function loadDismissedFailureKey(): string {
  try {
    return window.localStorage.getItem(DISMISSED_FAILURE_KEY) || ''
  } catch {
    return ''
  }
}

function saveDismissedFailureKey(key: string) {
  try {
    window.localStorage.setItem(DISMISSED_FAILURE_KEY, key)
  } catch {
    /* 隐私模式或只读存储忽略 */
  }
}

function ttsEngineLabel(engine: string, hasAudio: boolean): string {
  if (!hasAudio || engine === 'mock') return '浏览器朗读'
  if (engine === 'cloud') return '云端 CosyVoice'
  if (engine === 'cloud-cache') return '云端缓存'
  if (engine === 'piper') return '本地 piper'
  return engine || '未知'
}

/**
 * 判定当前前端是否应播放该条 TTS 事件：
 * - both：车载屏与远端控制台均播放（如远程点动/急停/低电量）；
 * - vehicle：仅车载屏 Kiosk 播放（如 /ws/wake 免唤醒 cabin 通道的任务、追问、确认与失败播报）；
 * - device：仅发起该请求的本端播放（若未带 clientId 则兼容播放）。
 */
export function shouldPlayTtsEvent(
  target: string,
  isKiosk: boolean,
  eventClientId?: string | null,
  myClientId?: string | null
): boolean {
  if (target === 'both') return true
  if (target === 'vehicle') return isKiosk
  if (target === 'device') {
    const eid = (eventClientId || '').trim()
    const mid = (myClientId || '').trim()
    if (!eid || !mid) return true
    return eid === mid
  }
  return false
}

function playbackVolume(): number {
  try {
    if (!useConsoleStore().isKiosk) return 1
    return Math.min(1, Math.max(0, useHmiStore().settings.volume / 100))
  } catch {
    return 1
  }
}

function markSpeaking(on: boolean) {
  try {
    useSessionStore().speaking = on
  } catch {
    /* 应用尚未挂载 */
  }
}

function speakBrowser(text: string, style: string) {
  if (!('speechSynthesis' in window)) return
  const u = new SpeechSynthesisUtterance(text)
  u.lang = 'zh-CN'
  u.volume = playbackVolume()
  u.rate = style === 'fail' ? 0.9 : style === 'wake' ? 1.1 : 1.05
  const voices = window.speechSynthesis.getVoices()
  const female = voices.find((v) => /female|Xiaoxiao|Tingting|Yaoyao|中文/.test(v.name))
  if (female) u.voice = female
  u.onend = () => markSpeaking(false)
  window.speechSynthesis.cancel()
  markSpeaking(true)
  window.speechSynthesis.speak(u)
}

/** 常驻 AudioContext 播放通道：每次 new Audio 都会重开输出流，设备休眠时
 *  开头 1~2 字会被流建立延迟吃掉；首次播放创建并复用同一 AudioContext 保持链路热备，
 *  配合服务端前导静音垫覆盖硬件唤醒期。失败回退浏览器 speechSynthesis。 */
let audioCtx: AudioContext | null = null
let currentSrc: AudioBufferSourceNode | null = null

function ensureAudioCtx(): AudioContext {
  if (!audioCtx) audioCtx = new AudioContext()
  if (audioCtx.state === 'suspended') void audioCtx.resume()
  return audioCtx
}

function base64ToArrayBuffer(b64: string): ArrayBuffer {
  const bin = atob(b64)
  const bytes = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i)
  return bytes.buffer
}

/**
 * 计算安全归一化增益：云端 CosyVoice 缓存音频峰值常在 -17~-12 dBFS（RMS 约 -31 dBFS），
 * 自动放大至目标峰值约 -1.1 dBFS（0.88），限制最大增益 5.5x 并配合后续限幅器防削波，
 * 使真实 TTS 与车端播报响度对齐，同时保留「播报音量」滑块的线性调节。
 */
function computeNormalizeGain(buf: AudioBuffer): number {
  let peak = 0
  for (let c = 0; c < buf.numberOfChannels; c++) {
    const ch = buf.getChannelData(c)
    for (let i = 0; i < ch.length; i++) {
      const a = Math.abs(ch[i])
      if (a > peak) peak = a
    }
  }
  if (peak < 1e-4) return 1
  const TARGET_PEAK = 0.88
  const MAX_GAIN = 5.5
  if (peak >= TARGET_PEAK) return 1
  return Math.min(MAX_GAIN, TARGET_PEAK / peak)
}

async function playBase64Audio(audioBase64: string, text: string, style: string) {
  try {
    const ctx = ensureAudioCtx()
    const buf = await ctx.decodeAudioData(base64ToArrayBuffer(audioBase64))
    stopCurrentAudio()
    const src = ctx.createBufferSource()
    src.buffer = buf
    const norm = ctx.createGain()
    norm.gain.value = computeNormalizeGain(buf)
    const limiter = ctx.createDynamicsCompressor()
    limiter.threshold.value = -2
    limiter.knee.value = 6
    limiter.ratio.value = 12
    limiter.attack.value = 0.003
    limiter.release.value = 0.15
    const gain = ctx.createGain()
    gain.gain.value = playbackVolume()
    src.connect(norm)
    norm.connect(limiter)
    limiter.connect(gain)
    gain.connect(ctx.destination)
    src.onended = () => {
      if (currentSrc === src) currentSrc = null
      markSpeaking(false)
    }
    currentSrc = src
    markSpeaking(true)
    src.start()
    console.log('[forkai] TTS 音频播放(AudioContext)')
  } catch (e) {
    console.warn('[forkai] TTS 音频播放失败，回退 speechSynthesis:', e)
    speakBrowser(text, style)
  }
}

export function playTtsReply(audioBase64: string | null | undefined, text: string, style = 'ok'): Promise<void> {
  if (audioBase64) {
    return playBase64Audio(audioBase64, text, style)
  }
  if (text) {
    speakBrowser(text, style)
  }
  return Promise.resolve()
}

/** TTS 打断：停止当前 piper 音频与浏览器朗读（收到 asr_final 或离线急停时调用）。 */
export function stopCurrentAudio() {
  if (currentSrc) {
    try {
      currentSrc.stop()
    } catch {
      /* 已停止的 source 重复 stop 会抛 InvalidStateError，忽略 */
    }
    currentSrc = null
  }
  if ('speechSynthesis' in window) window.speechSynthesis.cancel()
  markSpeaking(false)
}

let eventWs: EventWs | null = null

export const useSessionStore = defineStore('session', {
  state: () => ({
    paired: !!getPairToken(),
    clientId: getClientId(),
    vehicleId: '',
    pairCode: '' as string,
    siteCode: '' as string,
    siteNonce: '' as string,
    siteExpiresAt: 0,
    siteHolderId: '' as string,
    iAmHolder: false,
    lastHeldIsLocal: false,
    lastHeldCanForce: null as boolean | null,
    lastUtterance: '',
    lastTtsEngine: '',
    lastIntent: '',
    listening: false,
    speaking: false,
    wakeArmed: false,
    flowStatus: 'idle',
    flowId: '' as string,
    currentNodeId: '' as string,
    flowNodeStates: {} as Record<string, string>,
    flowNodeFailures: {} as Record<string, FlowFailure>,
    flowIsLoop: false,
    flowIteration: 0,
    flowMaxIterations: 0,
    flowStopAfterRound: false,
    flowStartedTs: 0,
    lastFlowFailure: null as FlowFailure | null,
    activeFailure: null as FlowFailure | null,
    dismissedFailureKey: loadDismissedFailureKey(),
    activeHelpGuide: null as HelpGuide | null,
    helpCatalog: [] as HelpTopicItem[],
    helpCatalogOpen: false,
    logs: [] as string[]
  }),

  actions: {
    pushLog(line: string) {
      this.logs.unshift(`${new Date().toLocaleTimeString()} ${line}`)
      if (this.logs.length > 40) this.logs.pop()
    },

    connectEvents() {
      if (eventWs) return
      eventWs = new EventWs(
        (msg) => this.onEvent(msg),
        undefined,
        (connected) => {
          if (connected) {
            void useTraceStore().loadHistory()
            void getEngineStatus()
              .then((st) => this.syncEngineStatus(st))
              .catch(() => {})
          }
        }
      )
      eventWs.connect(getPairToken())
    },

    onEvent(msg: any) {
      if (!msg || !msg.type) return
      if (msg.type === 'tts') {
        const text = msg.payload?.text || ''
        const displayText = msg.payload?.displayText || text
        this.lastUtterance = displayText
        const audioBase64 = msg.payload?.audioBase64
        const engineLabel = ttsEngineLabel(String(msg.payload?.ttsEngine || ''), !!audioBase64)
        this.lastTtsEngine = engineLabel
        this.pushLog(`TTS[${engineLabel}]: ${text}`)
        const target = String(msg.payload?.target || 'device')
        const eventClientId = msg.payload?.clientId ? String(msg.payload.clientId) : ''
        let isKiosk = false
        try {
          isKiosk = useConsoleStore().isKiosk
        } catch {
          isKiosk = false
        }
        if (shouldPlayTtsEvent(target, isKiosk, eventClientId, this.clientId)) {
          const style = msg.payload?.style || 'ok'
          console.log(
            `[forkai] tts 事件: target=${target} kiosk=${isKiosk} engine=${engineLabel} text=${text} audioBase64长度=${(audioBase64 || '').length}`
          )
          // 有真实音频优先播放；否则回退浏览器 speechSynthesis
          if (audioBase64) {
            playBase64Audio(audioBase64, text, style)
          } else {
            console.log('[forkai] 无 audioBase64，走 speechSynthesis')
            speakBrowser(text, style)
          }
        }
      }
      if (msg.type === 'intent') {
        this.lastIntent = msg.payload?.intent?.name || ''
        if (msg.payload?.utterance) {
          this.lastUtterance = String(msg.payload.utterance)
        }
        const guide = msg.payload?.helpGuide as HelpGuide | undefined
        if (guide && guide.title) {
          const eventCid = String(msg.payload?.clientId || '')
          const ch = String(msg.payload?.channel || '')
          let isKiosk = false
          try {
            isKiosk = useConsoleStore().isKiosk
          } catch {
            isKiosk = false
          }
          if (!eventCid || eventCid === this.clientId || (isKiosk && ch === 'cabin')) {
            this.activeHelpGuide = { ...guide, ts: Date.now() }
            this.helpCatalogOpen = false
          }
        } else if (this.lastIntent === 'STOP') {
          this.activeHelpGuide = null
          this.helpCatalogOpen = false
        }
        this.pushLog(`意图: ${this.lastIntent} ${msg.payload?.ok ? 'OK' : 'FAIL'}`)
      }
      if (msg.type === 'site_changed') {
        const wasHolder = this.iAmHolder
        this.siteHolderId = msg.payload?.holderClientId || ''
        if (typeof msg.payload?.remainingMs === 'number') {
          this.siteExpiresAt = Date.now() + Math.max(0, msg.payload.remainingMs)
        } else if (typeof msg.payload?.serverNow === 'number' && typeof msg.payload?.expiresAt === 'number') {
          this.siteExpiresAt = Date.now() + Math.max(0, msg.payload.expiresAt - msg.payload.serverNow)
        } else {
          this.siteExpiresAt = msg.payload?.expiresAt || 0
        }
        this.iAmHolder = !!this.siteHolderId && this.siteHolderId === this.clientId
        this.pushLog(this.iAmHolder ? '已获得现场点动权' : '现场点动权变更')
        if (wasHolder && !this.iAmHolder && msg.payload?.stolen) {
          ElMessage.warning('控制权已被收回')
        }
      }
      if (
        msg.type === 'console_state' ||
        msg.type === 'console_estop' ||
        msg.type === 'join_consumed' ||
        msg.type === 'setup_changed'
      ) {
        useConsoleStore().onEvent(msg)
      }
      if (msg.type === 'direct_driver_status') {
        useRobotStore().applyDirectDriver(msg.payload)
      }
      if (msg.type === 'hmi_settings') {
        useHmiStore().onEvent(msg.payload || {})
      }
      if (msg.type === 'providers_changed') {
        window.dispatchEvent(new Event('forkai-providers-changed'))
      }
      if (msg.type === 'map_changed') {
        const robot = useRobotStore()
        robot.bumpMapList()
        if (msg.payload?.reloaded !== false) {
          const name = typeof msg.payload?.name === 'string' ? msg.payload.name : ''
          void robot.refreshMap(name || undefined)
        }
      }
      if (msg.type === 'map_mode_changed' || msg.type === 'map_switch_started') {
        useRobotStore().bumpMapList()
      }
      if (msg.type === 'watchdog_stop') {
        this.pushLog('看门狗停车')
      }
      if (msg.type === 'asr_final') {
        // TTS 打断：识别出 final 指令时停播当前音频
        stopCurrentAudio()
        this.pushLog(`识别: ${msg.payload?.text || ''}`)
      }
      if (msg.type === 'wake_armed') {
        this.wakeArmed = true
        setTimeout(() => {
          this.wakeArmed = false
        }, 12000)
      }
      if (msg.type === 'trace') {
        useTraceStore().onTrace(msg.payload)
      }
      if (msg.type === 'mission') {
        useTraceStore().onMission(msg.payload)
      }
      if (msg.type === 'flow_event') {
        const p = msg.payload || {}
        if (p.flowStatus) this.flowStatus = p.flowStatus
        if (p.flowId) this.flowId = p.flowId
        if (p.nodeId) this.currentNodeId = p.nodeId
        if (p.nodeStates && typeof p.nodeStates === 'object') {
          this.flowNodeStates = { ...p.nodeStates }
        } else if (p.nodeId && p.nodeStatus) {
          this.flowNodeStates = { ...this.flowNodeStates, [p.nodeId]: p.nodeStatus }
        }
        if (p.nodeFailures && typeof p.nodeFailures === 'object') {
          this.flowNodeFailures = { ...p.nodeFailures }
        }
        if (typeof p.isLoop === 'boolean') this.flowIsLoop = p.isLoop
        if (typeof p.iteration === 'number') this.flowIteration = p.iteration
        if (typeof p.maxIterations === 'number') this.flowMaxIterations = p.maxIterations
        if (typeof p.stopAfterRound === 'boolean') this.flowStopAfterRound = p.stopAfterRound
        if (typeof p.startedTs === 'number') this.flowStartedTs = p.startedTs
        if (p.flowStatus === 'running') {
          this.activeFailure = null
          this.lastFlowFailure = null
        }
        if (p.flowStatus === 'failed' && p.failure && typeof p.failure === 'object') {
          const fail = p.failure as FlowFailure
          this.lastFlowFailure = fail
          this.activeFailure = fail
        }
        if (['succeeded', 'failed', 'cancelled', 'idle'].includes(p.flowStatus)) {
          this.currentNodeId = ''
        }
      }
      if (msg.type === 'flow_failure_acked') {
        const key = failureFingerprint(this.activeFailure || this.lastFlowFailure)
        if (key) {
          this.dismissedFailureKey = key
          saveDismissedFailureKey(key)
        }
        this.activeFailure = null
      }
    },

    dismissFailure() {
      const key = failureFingerprint(this.activeFailure || this.lastFlowFailure)
      if (key) {
        this.dismissedFailureKey = key
        saveDismissedFailureKey(key)
      }
      this.activeFailure = null
      void ackFlowFailure().catch(() => {})
    },

    syncEngineStatus(st: EngineStatus) {
      this.flowStatus = st.flowStatus
      this.flowId = st.flowId || ''
      this.currentNodeId = st.currentNodeId || ''
      this.flowNodeStates = st.nodeStates || {}
      this.flowNodeFailures = st.nodeFailures || {}
      this.flowIsLoop = !!st.isLoop
      this.flowIteration = st.iteration ?? 0
      this.flowMaxIterations = st.maxIterations ?? 0
      this.flowStopAfterRound = !!st.stopAfterRound
      this.flowStartedTs = st.startedTs ?? 0
      if (st.lastFailure && typeof st.lastFailure === 'object') {
        this.lastFlowFailure = st.lastFailure
        const key = failureFingerprint(st.lastFailure)
        if (st.flowStatus === 'failed' && !st.failureAcked && key !== this.dismissedFailureKey) {
          this.activeFailure = st.lastFailure
        } else {
          this.activeFailure = null
        }
      } else {
        this.lastFlowFailure = null
        this.activeFailure = null
      }
    },

    async refreshPairCode() {
      const pending = await getPairPending()
      if (pending.code) {
        this.pairCode = pending.code
        return
      }
      const started = await startPair()
      this.pairCode = started.code
    },

    async doConfirmPair(code: string) {
      const res = await confirmPair(code)
      setPairSession(res.pairToken, res.clientId)
      this.paired = true
      this.clientId = res.clientId
      this.vehicleId = res.vehicleId
      this.connectEvents()
      await this.refreshSite()
      return res
    },

    async pairAsLocal(kioskToken: string) {
      const res = await pairLocal(kioskToken)
      setPairSession(res.pairToken, res.clientId)
      this.paired = true
      this.clientId = res.clientId
      this.vehicleId = res.vehicleId
      this.connectEvents()
      await this.refreshSite()
      return res
    },

    async pairByJoin(ticket: string) {
      const res = await joinByTicket(ticket)
      setPairSession(res.pairToken, res.clientId)
      this.paired = true
      this.clientId = res.clientId
      this.vehicleId = res.vehicleId
      this.connectEvents()
      await this.refreshSite()
      return res
    },

    logout() {
      clearPairSession()
      this.paired = false
      this.clientId = ''
      this.iAmHolder = false
      if (eventWs) {
        eventWs.close()
        eventWs = null
      }
    },

    async refreshSite() {
      if (!this.paired) return
      const site = await getSite()
      this.vehicleId = site.vehicleId
      this.siteCode = site.code
      this.siteNonce = site.nonce
      if (site.session) {
        if (typeof site.session.remainingMs === 'number') {
          this.siteExpiresAt = Date.now() + Math.max(0, site.session.remainingMs)
        } else if (typeof site.serverNow === 'number' && typeof site.session.expiresAt === 'number') {
          this.siteExpiresAt = Date.now() + Math.max(0, site.session.expiresAt - site.serverNow)
        } else {
          this.siteExpiresAt = site.session.expiresAt
        }
        this.siteHolderId = site.session.holderClientId
        this.iAmHolder = site.session.holderClientId === this.clientId
      } else {
        this.siteExpiresAt = 0
        this.siteHolderId = ''
        this.iAmHolder = false
      }
    },

    async doUnlock(opts: { code?: string; nonce?: string; force?: boolean; local?: boolean }) {
      this.lastHeldIsLocal = false
      this.lastHeldCanForce = null
      try {
        await unlockSite(opts)
        await this.refreshSite()
        return true
      } catch (e: any) {
        if (e?.response?.status === 409) {
          const data = e?.response?.data
          this.lastHeldIsLocal = Boolean(data?.holderIsLocal)
          this.lastHeldCanForce = typeof data?.canForce === 'boolean' ? data.canForce : null
          return 'held'
        }
        throw e
      }
    },

    async doEndSite() {
      await endSite(false)
      await this.refreshSite()
    },

    async sendText(text: string, channel: 'cabin' | 'ptt') {
      this.listening = false
      const res = await voiceText(text, channel)
      if (res.utterance) this.lastUtterance = res.utterance
      if (res.intent?.name) this.lastIntent = res.intent.name
      if (res.helpGuide && res.helpGuide.title) {
        this.activeHelpGuide = { ...res.helpGuide, ts: Date.now() }
        this.helpCatalogOpen = false
      } else if (res.intent?.name === 'STOP') {
        this.activeHelpGuide = null
        this.helpCatalogOpen = false
      }
      this.pushLog(`我说: ${text}`)
      return res
    },

    dismissHelpGuide() {
      this.activeHelpGuide = null
      this.helpCatalogOpen = false
    },

    async loadHelpCatalog() {
      if (this.helpCatalog.length > 0) return this.helpCatalog
      try {
        const res = await getHelpCatalog()
        this.helpCatalog = Array.isArray(res?.topics) ? res.topics : []
      } catch {
        /* 离线或未配对时忽略 */
      }
      return this.helpCatalog
    },

    applyQueryParams() {
      const q = new URLSearchParams(window.location.search)
      const site = q.get('site')
      const v = q.get('v')
      if (v) this.vehicleId = v
      return { siteNonce: site || '' }
    }
  }
})
