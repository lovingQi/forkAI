/**
 * 车载屏虚拟键盘语音听写（纯 ASR 转文字）：
 * - 通过 /ws/audio 的 channel="dictate" 只做语音识别并返回纯文本，
 *   绝不触发 NLU、播报 TTS 或任何车辆执行动作。
 * - 听写期间自动暂停免唤醒麦，结束/取消后恢复，防止与唤醒词引擎抢麦。
 */
import { onBeforeUnmount, ref } from 'vue'
import { AudioWs, MicCapture, type AudioFinalMessage } from '@/api/audio'
import { getPairToken } from '@/api/http'
import { useHmiStore } from '@/hmi/stores/hmi'

export type DictationStatus = 'idle' | 'listening' | 'recognizing'

const MAX_LISTEN_MS = 12_000
const RECOGNIZE_TIMEOUT_MS = 20_000
const DICTATE_TAIL_MS = 250

export function useVoiceDictation(onResult: (text: string) => void) {
  const hmi = useHmiStore()
  const status = ref<DictationStatus>('idle')
  const hint = ref('')

  let capture: MicCapture | null = null
  let audioWs: AudioWs | null = null
  let generation = 0
  let streaming = false
  let ready = false
  let finishing = false
  let maxTimer = 0
  let timeoutTimer = 0
  let tailTimer = 0
  const prebuf: ArrayBuffer[] = []

  function clearTimers() {
    if (maxTimer) {
      window.clearTimeout(maxTimer)
      maxTimer = 0
    }
    if (timeoutTimer) {
      window.clearTimeout(timeoutTimer)
      timeoutTimer = 0
    }
    if (tailTimer) {
      window.clearTimeout(tailTimer)
      tailTimer = 0
    }
  }

  function releaseMicAndWake() {
    if (capture) {
      capture.stop()
      capture = null
    }
    hmi.resumeWakeAfterPtt()
  }

  function onPcm(pcm: ArrayBuffer) {
    if (streaming && audioWs) {
      audioWs.sendPcm(pcm)
      return
    }
    if (status.value === 'listening' || finishing) {
      prebuf.push(pcm)
    }
  }

  function flushPrebuf() {
    if (audioWs) {
      for (const chunk of prebuf) audioWs.sendPcm(chunk)
    }
    prebuf.length = 0
  }

  function onFinal(msg: AudioFinalMessage, ws: AudioWs) {
    if (audioWs !== ws) return
    clearTimers()
    streaming = false
    ready = false
    finishing = false
    status.value = 'idle'
    ws.close()
    audioWs = null
    releaseMicAndWake()

    const text = String(msg.text || '').trim()
    if (msg.succeed !== false && text) {
      hint.value = ''
      onResult(text)
      return
    }
    if (msg.errorCode === 'asr_empty') {
      hint.value = '未听清，请靠近麦克风重试或用拼音输入'
    } else if (msg.message) {
      hint.value = msg.message
    } else {
      hint.value = '语音识别不可用，请使用离线拼音输入'
    }
  }

  async function start(): Promise<void> {
    if (status.value !== 'idle') return
    hint.value = ''

    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      hint.value = '当前非安全上下文，麦克风不可用，请用离线拼音输入'
      return
    }

    const gen = ++generation
    finishing = false
    ready = false
    streaming = false
    prebuf.length = 0
    status.value = 'listening'
    hmi.pauseWakeForPtt()

    const micPromise = (async () => {
      try {
        capture = new MicCapture()
        await capture.start(onPcm)
        return true
      } catch {
        capture?.stop()
        capture = null
        hint.value = '无法打开麦克风，请检查麦权限或用离线拼音输入'
        return false
      }
    })()

    const wsPromise = (async () => {
      const ws = new AudioWs(
        (partialText) => {
          if (audioWs === ws && partialText) hint.value = partialText
        },
        (msg) => onFinal(msg, ws),
        () => {
          if (audioWs === ws) {
            clearTimers()
            audioWs = null
            status.value = 'idle'
            releaseMicAndWake()
          }
        }
      )
      audioWs = ws
      try {
        await ws.connect(getPairToken(), 'dictate')
        return audioWs === ws
      } catch {
        if (audioWs === ws) audioWs = null
        hint.value = '语音识别通道未连接，请使用离线拼音输入'
        return false
      }
    })()

    const [micOk, wsOk] = await Promise.all([micPromise, wsPromise])
    if (gen !== generation) {
      releaseMicAndWake()
      return
    }
    if (!micOk || !wsOk) {
      status.value = 'idle'
      prebuf.length = 0
      audioWs?.close()
      audioWs = null
      releaseMicAndWake()
      return
    }

    flushPrebuf()
    ready = true
    if (status.value !== 'listening') {
      finish()
      return
    }
    streaming = true
    maxTimer = window.setTimeout(() => {
      if (status.value === 'listening') stop()
    }, MAX_LISTEN_MS)
  }

  function finish() {
    if (finishing) return
    finishing = true
    ready = false
    clearTimers()
    const ws = audioWs
    if (!ws) {
      streaming = false
      status.value = 'idle'
      releaseMicAndWake()
      return
    }
    const gen = generation
    status.value = 'recognizing'
    hint.value = '正在识别语音…'
    streaming = true
    tailTimer = window.setTimeout(() => {
      tailTimer = 0
      void (async () => {
        if (gen !== generation || audioWs !== ws) return
        if (capture) await capture.flushAsync()
        if (gen !== generation || audioWs !== ws) return
        flushPrebuf()
        streaming = false
        if (capture) {
          capture.stop()
          capture = null
        }
        ws.end()
        timeoutTimer = window.setTimeout(() => {
          if (audioWs === ws && status.value === 'recognizing') {
            status.value = 'idle'
            hint.value = '语音识别超时，请改用离线拼音输入'
            ws.close()
            audioWs = null
            hmi.resumeWakeAfterPtt()
          }
        }, RECOGNIZE_TIMEOUT_MS)
      })()
    }, DICTATE_TAIL_MS)
  }

  function stop() {
    if (status.value !== 'listening') return
    if (ready) {
      finish()
    } else {
      // 尚未建链完成就被用户点停，转入 recognizing 等建链后立刻 finish
      status.value = 'recognizing'
      hint.value = '正在识别语音…'
    }
  }

  function toggle() {
    if (status.value === 'idle') {
      void start()
    } else if (status.value === 'listening') {
      stop()
    } else {
      cancel()
    }
  }

  function cancel() {
    generation += 1
    clearTimers()
    status.value = 'idle'
    streaming = false
    ready = false
    finishing = false
    prebuf.length = 0
    if (audioWs) {
      audioWs.close()
      audioWs = null
    }
    releaseMicAndWake()
  }

  function clearHint() {
    hint.value = ''
  }

  onBeforeUnmount(cancel)

  return {
    status,
    hint,
    start,
    stop,
    toggle,
    cancel,
    clearHint
  }
}
