/** 待机眼睛。同一时间只做一个动作：跟手 > 心情 > 眨眼/张望/打哈欠。 */
export type EyeMood = 'normal' | 'sleepy' | 'listening' | 'speaking' | 'sad'

export interface EyePose {
  lid: number
  lookX: number
  lookY: number
  brow: number
  scale: number
}

export class EyesEngine {
  mood: EyeMood = 'normal'
  follow: { x: number; y: number } | null = null
  reduced = false
  pose: EyePose = { lid: 0, lookX: 0, lookY: 0, brow: 0, scale: 1 }
  private raf = 0
  private running = false
  private nextBlink = 0
  private nextGlance = 0
  private nextYawn = 0
  private action: 'none' | 'blink' | 'glance' | 'yawn' = 'none'
  private actionFrom = 0
  private actionDur = 0
  private glance = { x: 0, y: 0 }

  setMood(mood: EyeMood) {
    this.mood = mood
  }

  lookAt(x: number, y: number) {
    this.follow = { x: clamp(x), y: clamp(y) }
  }

  clearLook() {
    this.follow = null
  }

  start() {
    if (this.running) return
    this.running = true
    const now = performance.now()
    this.nextBlink = now + rand(2000, 6000)
    this.nextGlance = now + rand(6000, 12000)
    this.nextYawn = now + rand(40000, 90000)
    const loop = (t: number) => {
      if (!this.running) return
      this.step(t)
      this.raf = requestAnimationFrame(loop)
    }
    this.raf = requestAnimationFrame(loop)
  }

  stop() {
    this.running = false
    cancelAnimationFrame(this.raf)
  }

  private step(now: number) {
    if (this.reduced) {
      this.pose = { lid: 0, lookX: 0, lookY: 0, brow: 0, scale: 1 }
      return
    }
    if (this.follow) {
      this.action = 'none'
      this.pose = {
        lid: this.baseLid(),
        lookX: this.follow.x,
        lookY: this.follow.y,
        brow: this.mood === 'sad' ? -0.6 : 0.3,
        scale: 1.05
      }
      return
    }
    if (this.action !== 'none' && now - this.actionFrom > this.actionDur) this.action = 'none'
    if (this.action === 'none') {
      if (now > this.nextYawn) {
        this.begin('yawn', now, 900)
        this.nextYawn = now + rand(40000, 90000)
      } else if (now > this.nextBlink) {
        this.begin('blink', now, 150)
        this.nextBlink = now + rand(2000, 6000)
      } else if (now > this.nextGlance) {
        this.glance = { x: rand(-0.7, 0.7), y: rand(-0.4, 0.4) }
        this.begin('glance', now, 800)
        this.nextGlance = now + rand(6000, 12000)
      }
    }
    const p = this.actionProgress(now)
    let lid = this.baseLid()
    let lookX = 0
    let lookY = this.mood === 'listening' ? -0.25 : 0
    let scale = this.mood === 'listening' ? 1.12 : 1
    if (this.action === 'blink') lid = Math.sin(p * Math.PI)
    if (this.action === 'yawn') lid = Math.max(lid, Math.sin(p * Math.PI) * 0.75)
    if (this.action === 'glance') {
      lookX = this.glance.x
      lookY = this.glance.y
    }
    if (this.mood === 'speaking') lookY += Math.sin(now / 140) * 0.08
    this.pose = { lid, lookX, lookY, brow: this.mood === 'sad' ? -0.7 : 0, scale }
  }

  private begin(action: 'blink' | 'glance' | 'yawn', now: number, dur: number) {
    this.action = action
    this.actionFrom = now
    this.actionDur = dur
  }

  private actionProgress(now: number) {
    if (this.action === 'none') return 0
    return Math.min(1, (now - this.actionFrom) / this.actionDur)
  }

  private baseLid() {
    return this.mood === 'sleepy' ? 0.38 : 0
  }
}

function rand(min: number, max: number) {
  return min + Math.random() * (max - min)
}

function clamp(n: number) {
  return Math.max(-1, Math.min(1, n))
}
