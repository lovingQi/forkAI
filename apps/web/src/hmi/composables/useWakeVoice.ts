/**
 * 车载屏离线唤醒与免按键连续对话控制器（仅在 Kiosk 模式且开启语音唤醒时运行）。
 *
 * 链路：MicCapture (16kHz PCM16) → /ws/wake → sherpa-onnx KWS 3.3M →
 *   命中唤醒词 → 弹出语音浮层 + 播报「好的，我在」→ 播报完 300ms 后自动听指令（VAD）→
 *   云端高精度 ASR + NLU/LLM → 播报回复 → 连续对话窗口（默认 15s）→ 超时自动收起回待命。
 */
import { computed, onBeforeUnmount, watch } from 'vue'
import { MicCapture } from '@/api/audio'
import { getPairToken } from '@/api/http'
import { config } from '@/config'
import { useConsoleStore } from '@/stores/console'
import { playTtsReply, stopCurrentAudio, useSessionStore } from '@/stores/session'
import { useHmiStore } from '@/hmi/stores/hmi'

const ECHO_GUARD_MS = 320
const RECONNECT_MS = 3000

export function useWakeVoice() {
  const consoleStore = useConsoleStore()
  const session = useSessionStore()
  const hmi = useHmiStore()

  const active = computed(
    () => consoleStore.isKiosk && session.paired && hmi.settings.wakeEnabled
  )

  let ws: WebSocket | null = null
  let mic: MicCapture | null = null
  let reconnectTimer: number | null = null
  let guardTimer: number | null = null
  let fallbackTtsTimer: number | null = null
  let disposed = false
  let pausedForPtt = false
  let echoBlocked = false
  let awaitingTtsDone = false

  function sendJson(obj: Record<string, unknown>) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify(obj))
      } catch {
        /* ignore send failure */
      }
    }
  }

  function clearTimers() {
    if (reconnectTimer !== null) {
      window.clearTimeout(reconnectTimer)
      reconnectTimer = null
    }
    if (guardTimer !== null) {
      window.clearTimeout(guardTimer)
      guardTimer = null
    }
    if (fallbackTtsTimer !== null) {
      window.clearTimeout(fallbackTtsTimer)
      fallbackTtsTimer = null
    }
  }

  function finishTtsWait() {
    if (fallbackTtsTimer !== null) {
      window.clearTimeout(fallbackTtsTimer)
      fallbackTtsTimer = null
    }
    if (guardTimer !== null) {
      window.clearTimeout(guardTimer)
      guardTimer = null
    }
    echoBlocked = true
    guardTimer = window.setTimeout(() => {
      guardTimer = null
      echoBlocked = false
      sendJson({ event: 'tts_state', speaking: false })
      if (awaitingTtsDone) {
        awaitingTtsDone = false
        sendJson({ event: 'tts_done' })
      }
    }, ECHO_GUARD_MS)
  }

  function armTtsWait(timeoutMs = 1500) {
    awaitingTtsDone = true
    if (fallbackTtsTimer !== null) window.clearTimeout(fallbackTtsTimer)
    // 如果回复没有触发 session.speaking（例如静音或无音频），兜底推进到下一状态
    fallbackTtsTimer = window.setTimeout(() => {
      fallbackTtsTimer = null
      if (awaitingTtsDone && !session.speaking) {
        finishTtsWait()
      }
    }, timeoutMs)
  }

  function onPcm(pcm: ArrayBuffer) {
    // 仅 PTT 按键录音期间暂停唤醒推流；TTS 播报期与回声保护期继续推流给服务端，
    // 由服务端按 tts_state 严格隔离（只喂离线急停词 spotter，不喂唤醒词与 VAD），
    // 消除车辆起步/长播报期间喊「停/停止/急停」的失聪窗口。
    if (pausedForPtt) return
    if (ws && ws.readyState === WebSocket.OPEN) {
      // 背压保护：发送队列积压超过 64KB 时丢弃新帧，防止语音通道拥塞导致浏览器内存持续增长
      if (ws.bufferedAmount > 65536) return
      try {
        ws.send(pcm)
      } catch {
        /* ignore */
      }
    }
  }

  async function ensureMic(): Promise<boolean> {
    if (!mic) mic = new MicCapture()
    mic.setHandler(onPcm)
    if (mic.running) return true
    try {
      await mic.start(onPcm)
      return true
    } catch {
      return false
    }
  }

  function teardown(keepState = false) {
    clearTimers()
    awaitingTtsDone = false
    echoBlocked = false
    if (ws) {
      try {
        ws.onclose = null
        ws.onerror = null
        ws.onmessage = null
        ws.close()
      } catch {
        /* ignore */
      }
      ws = null
    }
    if (mic) {
      mic.stop()
      mic = null
    }
    if (!keepState) {
      hmi.wakeState = 'off'
      hmi.wakeHint = ''
    }
  }

  function scheduleReconnect() {
    if (disposed || !active.value || reconnectTimer !== null) return
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = null
      void connect()
    }, RECONNECT_MS)
  }

  async function connect() {
    if (disposed || !active.value) return
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return
    const token = getPairToken()
    if (!token) return

    const micOk = await ensureMic()
    if (!micOk || disposed || !active.value) {
      hmi.wakeState = 'off'
      scheduleReconnect()
      return
    }

    const sock = new WebSocket(`${config.wsBase}/wake`)
    ws = sock

    sock.onopen = () => {
      if (ws !== sock) return
      sock.send(JSON.stringify({ pairToken: token }))
    }

    sock.onmessage = (ev) => {
      if (ws !== sock) return
      let msg: any
      try {
        msg = JSON.parse(String(ev.data))
      } catch {
        return
      }
      const type = msg?.type
      if (type === 'wake_ready') {
        const st = msg.status || {}
        hmi.wakeAvailable = Boolean(st.available)
        hmi.wakeError = String(st.error || '')
        return
      }
      if (type === 'wake_detected') {
        hmi.idle = false
        hmi.voiceOpen = true
        hmi.wakeState = 'replying'
        const reply = String(msg.utterance || '好的，我在')
        hmi.wakeHint = reply
        session.lastUtterance = reply
        echoBlocked = true
        sendJson({ event: 'tts_state', speaking: true })
        armTtsWait(2500)
        void playTtsReply(msg.audioBase64, reply, 'wake')
        return
      }
      if (type === 'wake_sleep_ack') {
        hmi.wakeState = 'replying'
        const reply = String(msg.utterance || '好的，有需要随时叫我')
        hmi.wakeHint = reply
        session.lastUtterance = reply
        echoBlocked = true
        sendJson({ event: 'tts_state', speaking: true })
        armTtsWait(2500)
        void playTtsReply(msg.audioBase64, reply, 'ok')
        return
      }
      if (type === 'wake_state') {
        const st = String(msg.state || 'standby')
        if (st === 'standby') {
          hmi.wakeState = 'standby'
          hmi.wakeHint = ''
          if (msg.reason === 'timeout' || msg.reason === 'sleep' || msg.reason === 'done') {
            hmi.voiceOpen = false
          }
        } else if (st === 'listening') {
          hmi.wakeState = 'listening'
          hmi.wakeHint = String(msg.hint || '正在聆听，请直接说指令…')
          hmi.voiceOpen = true
        } else if (st === 'recognizing') {
          hmi.wakeState = 'recognizing'
          hmi.wakeHint = '识别中…'
        }
        return
      }
      if (type === 'wake_vad') {
        if (msg.speaking) {
          hmi.wakeState = 'speaking'
          hmi.wakeHint = '正在收音…'
        }
        return
      }
      if (type === 'wake_result') {
        if (msg.offlineStop) {
          stopCurrentAudio()
        }
        if (msg.text) session.pushLog(`我说: ${msg.text}`)
        if (msg.utterance) {
          session.lastUtterance = String(msg.utterance)
          hmi.wakeState = 'replying'
          hmi.wakeHint = msg.awaiting ? '请核对以下任务明细' : String(msg.utterance)
          echoBlocked = true
          sendJson({ event: 'tts_state', speaking: true })
          armTtsWait(2500)
        }
      }
    }

    sock.onerror = () => {
      /* 由 onclose 处理重连 */
    }

    sock.onclose = (ev) => {
      if (ws === sock) ws = null
      if (ev.code === 4404) {
        hmi.wakeAvailable = false
        hmi.wakeState = 'off'
        return
      }
      hmi.wakeState = 'off'
      scheduleReconnect()
    }
  }

  watch(
    () => session.speaking,
    (speaking, prev) => {
      if (!ws || ws.readyState !== WebSocket.OPEN) return
      if (speaking) {
        if (guardTimer !== null) {
          window.clearTimeout(guardTimer)
          guardTimer = null
        }
        if (fallbackTtsTimer !== null) {
          window.clearTimeout(fallbackTtsTimer)
          fallbackTtsTimer = null
        }
        echoBlocked = true
        sendJson({ event: 'tts_state', speaking: true })
      } else if (prev) {
        finishTtsWait()
      }
    }
  )

  watch(
    active,
    (on) => {
      if (on) {
        void connect()
      } else {
        teardown(false)
      }
    },
    { immediate: true }
  )

  hmi.registerWakeHooks({
    pauseForPtt() {
      pausedForPtt = true
      sendJson({ event: 'pause' })
    },
    resumeAfterPtt() {
      pausedForPtt = false
      sendJson({ event: 'resume' })
    },
    sleepNow() {
      awaitingTtsDone = false
      sendJson({ event: 'sleep' })
      if (hmi.wakeState !== 'off') {
        hmi.wakeState = 'standby'
        hmi.wakeHint = ''
      }
    }
  })

  onBeforeUnmount(() => {
    disposed = true
    hmi.registerWakeHooks(null)
    teardown(false)
  })
}
