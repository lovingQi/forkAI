/** 按住说话。缓冲、通道和收尾与 VoiceBar 一致，不改 VoiceBar 本身。 */
import { onBeforeUnmount, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { AudioWs, MicCapture, type AudioFinalMessage } from '@/api/audio'
import { getPairToken } from '@/api/http'
import { useSessionStore } from '@/stores/session'

const PTT_TAIL_MS = 250

export function useVoicePtt() {
  const session = useSessionStore()
  const holding = ref(false)
  const recognizing = ref(false)
  const partial = ref('')
  const micBroken = ref(false)

  let capture: MicCapture | null = null
  let audioWs: AudioWs | null = null
  let generation = 0
  let streaming = false
  let ready = false
  let finishing = false
  let tailTimer: number | null = null
  const prebuf: ArrayBuffer[] = []

  function clearTailTimer() {
    if (tailTimer !== null) {
      window.clearTimeout(tailTimer)
      tailTimer = null
    }
  }

  function onPcm(pcm: ArrayBuffer) {
    if (streaming && audioWs) {
      audioWs.sendPcm(pcm)
      return
    }
    if (holding.value || finishing) prebuf.push(pcm)
  }

  function flushPrebuf() {
    if (audioWs) {
      for (const chunk of prebuf) audioWs.sendPcm(chunk)
    }
    prebuf.length = 0
  }

  async function ensureMic() {
    if (micBroken.value) return false
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      ElMessage.warning('当前为 HTTP 非安全地址，浏览器已禁用麦克风，请改用 HTTPS 访问')
      micBroken.value = true
      return false
    }
    if (!capture) capture = new MicCapture()
    capture.setHandler(onPcm)
    if (capture.running) return true
    try {
      await capture.start(onPcm)
      return true
    } catch {
      ElMessage.warning('无法开麦（无权限或无可用麦克风设备）')
      micBroken.value = true
      capture.stop()
      capture = null
      return false
    }
  }

  function onFinal(msg: AudioFinalMessage, ws: AudioWs) {
    recognizing.value = false
    partial.value = ''
    streaming = false
    if (msg.text) session.pushLog(`我说: ${msg.text}`)
    if (msg.utterance) session.lastUtterance = msg.utterance
    if (msg.intent?.name) session.lastIntent = msg.intent.name
    if (audioWs === ws) {
      ws.close()
      audioWs = null
    }
  }

  async function connectWs() {
    const ws = new AudioWs(
      (text) => {
        partial.value = text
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
      ElMessage.warning(`语音通道不可用：${e?.message || e}`)
      if (audioWs === ws) audioWs = null
      return false
    }
  }

  function finish() {
    if (finishing) return
    finishing = true
    ready = false
    session.listening = false
    const ws = audioWs
    if (!ws) {
      streaming = false
      return
    }
    const gen = generation
    recognizing.value = true
    // 松手后继续保留 250ms 尾音收音，再异步 flush AudioWorklet 最后一帧，防止末尾数字/汉字被截断
    streaming = true
    clearTailTimer()
    tailTimer = window.setTimeout(() => {
      tailTimer = null
      void (async () => {
        if (gen !== generation || audioWs !== ws) return
        if (capture) await capture.flushAsync()
        if (gen !== generation || audioWs !== ws) return
        flushPrebuf()
        streaming = false
        ws.end()
        window.setTimeout(() => {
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

  async function start() {
    if (holding.value || micBroken.value) return
    const gen = ++generation
    clearTailTimer()
    closeAudioWs()
    recognizing.value = false
    finishing = false
    ready = false
    streaming = false
    prebuf.length = 0
    holding.value = true
    session.listening = true
    partial.value = ''
    const [micOk, wsOk] = await Promise.all([ensureMic(), connectWs()])
    if (gen !== generation) return
    if (!micOk || !wsOk) {
      holding.value = false
      session.listening = false
      prebuf.length = 0
      closeAudioWs()
      return
    }
    flushPrebuf()
    ready = true
    if (!holding.value) {
      finish()
      return
    }
    streaming = true
  }

  function end() {
    if (!holding.value) return
    holding.value = false
    session.listening = false
    if (ready) finish()
  }

  function cancel() {
    generation += 1
    clearTailTimer()
    holding.value = false
    recognizing.value = false
    session.listening = false
    streaming = false
    ready = false
    finishing = false
    prebuf.length = 0
    audioWs?.close()
    audioWs = null
    capture?.stop()
    capture = null
  }

  onBeforeUnmount(cancel)

  return { holding, recognizing, partial, micBroken, start, end, cancel }
}
