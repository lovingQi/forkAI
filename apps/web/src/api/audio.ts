/**
 * 麦克风采集 + /ws/audio 客户端。
 * MicCapture：getUserMedia → AudioContext + AudioWorklet（ScriptProcessor 兜底）
 *   → 重采样到 16kHz PCM16 → 回调 ArrayBuffer。
 * AudioWs：连 /ws/audio，首帧发 {pairToken, channel}，之后发二进制 PCM；
 *   收 {"type":"partial"|"final"|"error"}。
 */
import { config } from '@/config'

export type PcmHandler = (pcm: ArrayBuffer) => void

const TARGET_RATE = 16000
const PREFERRED_MIC_KEY = 'forkai_preferred_mic'
const DEFAULT_PREFERRED_MIC_PATTERNS = [/AIUI-USB-MC/i, /XF[_\s-]?AIUI/i, /iFLYTEK/i, /科大讯飞/]

/** 优先匹配车载科大讯飞等外置麦克风，未命中或无权限标签时返回 undefined 回落系统默认源。 */
async function resolvePreferredMicDeviceId(): Promise<string | undefined> {
  if (!navigator.mediaDevices?.enumerateDevices) return undefined
  try {
    const devices = await navigator.mediaDevices.enumerateDevices()
    const inputs = devices.filter((d) => d.kind === 'audioinput' && d.deviceId && d.label)
    if (!inputs.length) return undefined

    let custom = ''
    try {
      custom = (localStorage.getItem(PREFERRED_MIC_KEY) || '').trim().toLowerCase()
    } catch {
      /* ignore storage errors */
    }
    if (custom) {
      const hit = inputs.find((d) => d.label.toLowerCase().includes(custom))
      if (hit) return hit.deviceId
    }
    for (const pattern of DEFAULT_PREFERRED_MIC_PATTERNS) {
      const hit = inputs.find((d) => pattern.test(d.label))
      if (hit) return hit.deviceId
    }
  } catch {
    /* enumerateDevices 不可用时平滑回落默认设备 */
  }
  return undefined
}

// 内联 worklet：在音频线程内直接线性降采样到 16kHz PCM16 并攒满 100ms（1600 采样）后再 Transferable 投递，
// 把跨线程 IPC 从 ~375 次/秒降到 10 次/秒，消除主线程频繁唤醒与 number[] GC 开销。
const WORKLET_CODE = `
class PcmTapProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super()
    const opts = (options && options.processorOptions) || {}
    this.targetRate = opts.targetRate || 16000
    this.chunkSamples = Math.max(160, Math.floor((this.targetRate * (opts.chunkMs || 100)) / 1000))
    this.ratio = sampleRate / this.targetRate
    this.phase = 0
    this.lastSample = 0
    this.hasPrev = false
    this.out = new Int16Array(this.chunkSamples)
    this.outPos = 0
    this.port.onmessage = (e) => {
      if (e.data && e.data.type === 'flush') {
        if (this.outPos > 1) {
          const tail = this.out.slice(0, this.outPos)
          this.outPos = 0
          this.port.postMessage(tail.buffer, [tail.buffer])
        }
        if (typeof e.data.seq === 'number') {
          this.port.postMessage({ type: 'flushed', seq: e.data.seq })
        }
      }
    }
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0]
    if (!ch || !ch.length) return true
    const len = ch.length
    const ratio = this.ratio
    let pos = this.phase
    while (pos < len) {
      let v
      if (pos < 0) {
        const frac = pos + 1
        v = this.lastSample * (1 - frac) + ch[0] * frac
      } else {
        const i0 = Math.floor(pos)
        const i1 = i0 + 1
        if (i1 >= len) break
        const frac = pos - i0
        v = ch[i0] * (1 - frac) + ch[i1] * frac
      }
      if (v > 1) v = 1
      else if (v < -1) v = -1
      this.out[this.outPos++] = v < 0 ? v * 0x8000 : v * 0x7fff
      if (this.outPos >= this.chunkSamples) {
        const buf = this.out.buffer
        this.out = new Int16Array(this.chunkSamples)
        this.outPos = 0
        this.port.postMessage(buf, [buf])
      }
      pos += ratio
    }
    this.lastSample = ch[len - 1]
    this.hasPrev = true
    this.phase = pos - len
    return true
  }
}
registerProcessor('pcm-tap', PcmTapProcessor)
`

export class MicCapture {
  private ctx: AudioContext | null = null
  private stream: MediaStream | null = null
  private node: AudioWorkletNode | ScriptProcessorNode | null = null
  private workletNode: AudioWorkletNode | null = null
  private mute: GainNode | null = null
  private pending: number[] = []
  private srcRate = TARGET_RATE
  private onPcm: PcmHandler | null = null
  private flushSeq = 0
  private flushResolvers = new Map<number, () => void>()

  get running(): boolean {
    return this.stream != null
  }

  setHandler(onPcm: PcmHandler) {
    this.onPcm = onPcm
  }

  async start(onPcm: PcmHandler): Promise<void> {
    this.onPcm = onPcm
    if (this.running) return
    const preferredDeviceId = await resolvePreferredMicDeviceId()
    const audioConstraints: MediaTrackConstraints = {
      channelCount: 1,
      echoCancellation: true,
      noiseSuppression: true,
      ...(preferredDeviceId ? { deviceId: { ideal: preferredDeviceId } } : {})
    }
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: audioConstraints })
    this.ctx = new AudioContext()
    if (this.ctx.state === 'suspended') await this.ctx.resume()
    this.srcRate = this.ctx.sampleRate
    const source = this.ctx.createMediaStreamSource(this.stream)
    const mute = this.ctx.createGain()
    mute.gain.value = 0
    this.mute = mute
    if (this.ctx.audioWorklet) {
      try {
        const url = URL.createObjectURL(
          new Blob([WORKLET_CODE], { type: 'application/javascript' })
        )
        await this.ctx.audioWorklet.addModule(url)
        URL.revokeObjectURL(url)
        const node = new AudioWorkletNode(this.ctx, 'pcm-tap', {
          processorOptions: { targetRate: TARGET_RATE, chunkMs: 100 }
        })
        node.port.onmessage = (e) => {
          const buf = e.data
          if (buf instanceof ArrayBuffer && buf.byteLength && this.onPcm) {
            this.onPcm(buf)
          } else if (buf && typeof buf === 'object' && buf.type === 'flushed') {
            const seq = Number(buf.seq)
            const done = this.flushResolvers.get(seq)
            if (done) {
              this.flushResolvers.delete(seq)
              done()
            }
          }
        }
        source.connect(node)
        node.connect(mute)
        mute.connect(this.ctx.destination)
        this.node = node
        this.workletNode = node
        return
      } catch {
        /* 回落 ScriptProcessor */
      }
    }
    const emitChunk = (floats: Float32Array) => {
      if (this.pending.length > this.srcRate * 2) this.pending.length = 0
      for (let i = 0; i < floats.length; i++) this.pending.push(floats[i])
      const block = Math.max(1, Math.floor(this.srcRate * 0.1))
      while (this.pending.length >= block) {
        const seg = this.pending.splice(0, block)
        this.emitPcm(seg)
      }
    }
    const sp = this.ctx.createScriptProcessor(4096, 1, 1)
    sp.onaudioprocess = (e) => emitChunk(e.inputBuffer.getChannelData(0))
    source.connect(sp)
    sp.connect(mute)
    mute.connect(this.ctx.destination)
    this.node = sp
    this.workletNode = null
  }

  /** 松手时把不足 100ms 的尾巴也发出去（同步触发，AudioWorklet 下为异步回传）。 */
  flush() {
    if (this.workletNode) {
      try {
        this.workletNode.port.postMessage({ type: 'flush' })
      } catch {
        /* ignore */
      }
      return
    }
    if (this.pending.length < 2) {
      this.pending = []
      return
    }
    const seg = this.pending.splice(0)
    this.emitPcm(seg)
  }

  /** 松手时触发 flush 并等待 AudioWorklet 将尾帧回传投递完成，避免 audioWs.end() 抢跑截断尾音。 */
  flushAsync(timeoutMs = 150): Promise<void> {
    if (!this.workletNode) {
      this.flush()
      return Promise.resolve()
    }
    const seq = ++this.flushSeq
    return new Promise((resolve) => {
      let settled = false
      const done = () => {
        if (settled) return
        settled = true
        window.clearTimeout(timer)
        this.flushResolvers.delete(seq)
        resolve()
      }
      const timer = window.setTimeout(done, timeoutMs)
      this.flushResolvers.set(seq, done)
      try {
        this.workletNode!.port.postMessage({ type: 'flush', seq })
      } catch {
        done()
      }
    })
  }

  private emitPcm(seg: number[]) {
    if (!this.onPcm || !seg.length) return
    const buf = this.toPcm16(seg)
    if (buf.byteLength) this.onPcm(buf)
  }

  /** 线性插值重采样到 16kHz，转 PCM16 little-endian。 */
  private toPcm16(seg: number[]): ArrayBuffer {
    const ratio = this.srcRate / TARGET_RATE
    const nOut = Math.max(0, Math.floor(seg.length / ratio))
    if (!nOut) return new ArrayBuffer(0)
    const out = new Int16Array(nOut)
    for (let i = 0; i < nOut; i++) {
      const pos = i * ratio
      const i0 = Math.floor(pos)
      const i1 = Math.min(i0 + 1, seg.length - 1)
      const frac = pos - i0
      let v = seg[i0] * (1 - frac) + seg[i1] * frac
      v = Math.max(-1, Math.min(1, v))
      out[i] = v < 0 ? v * 0x8000 : v * 0x7fff
    }
    return out.buffer
  }

  stop() {
    this.flush()
    for (const done of this.flushResolvers.values()) done()
    this.flushResolvers.clear()
    if (this.node) {
      this.node.disconnect()
      this.node = null
    }
    this.workletNode = null
    if (this.mute) {
      this.mute.disconnect()
      this.mute = null
    }
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop())
      this.stream = null
    }
    if (this.ctx) {
      this.ctx.close().catch(() => {})
      this.ctx = null
    }
    this.pending = []
    this.onPcm = null
  }
}

export interface AudioFinalMessage {
  type: 'final'
  text: string
  succeed?: boolean
  intent?: { name: string }
  errorCode?: string
  message?: string
  utterance?: string
  audioBase64?: string
  target?: string
}

export class AudioWs {
  private ws: WebSocket | null = null

  constructor(
    private onPartial: (text: string) => void,
    private onFinal: (msg: AudioFinalMessage) => void,
    private onClosed?: () => void
  ) {}

  connect(pairToken: string, channel: 'ptt' | 'cabin' | 'dictate'): Promise<void> {
    return new Promise((resolve, reject) => {
      let settled = false
      try {
        this.ws = new WebSocket(`${config.wsBase}/audio`)
      } catch (e) {
        reject(e)
        return
      }
      this.ws.onopen = () => {
        this.ws!.send(JSON.stringify({ pairToken, channel }))
        settled = true
        resolve()
      }
      this.ws.onerror = () => {
        if (!settled) {
          settled = true
          reject(new Error('ws audio connect failed'))
        }
      }
      this.ws.onclose = (ev) => {
        if (!settled) {
          settled = true
          reject(new Error(`ws audio closed ${ev.code}`))
          return
        }
        this.onClosed && this.onClosed()
      }
      this.ws.onmessage = (ev) => {
        let msg: any
        try {
          msg = JSON.parse(ev.data)
        } catch {
          return
        }
        if (msg.type === 'partial') this.onPartial(String(msg.text || ''))
        else if (msg.type === 'final') this.onFinal(msg as AudioFinalMessage)
        else if (msg.type === 'error') console.warn('[forkai] /ws/audio error:', msg.error)
      }
    })
  }

  sendPcm(pcm: ArrayBuffer) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(pcm)
  }

  end() {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ event: 'end' }))
    }
  }

  close() {
    if (this.ws) {
      this.ws.onclose = null
      this.ws.close()
      this.ws = null
    }
  }
}
