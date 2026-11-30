/** 待机眼睛。同一时间只做一个动作：跟手 > 心情 > 眨眼/张望/打哈欠，并带阻尼平滑插值。 */
export type EyeMood = 'normal' | 'sleepy' | 'listening' | 'speaking' | 'sad'

export interface EyePose {
  lid: number
  lowerLid: number
  lookX: number
  lookY: number
  brow: number
  scale: number
  mood: EyeMood
}

export class EyesEngine {
  mood: EyeMood = 'normal'
  follow: { x: number; y: number } | null = null
  reduced = false
  pose: EyePose = { lid: 0, lowerLid: 0, lookX: 0, lookY: 0, brow: 0, scale: 1, mood: 'normal' }
  private raf = 0
  private running = false
  private lastNow = 0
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
    this.lastNow = now
    this.nextBlink = now + rand(2200, 5600)
    this.nextGlance = now + rand(5500, 11000)
    this.nextYawn = now + rand(38000, 85000)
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
    const dt = Math.min(0.05, Math.max(0.001, (now - this.lastNow) / 1000))
    this.lastNow = now

    if (this.reduced) {
      this.pose = { lid: 0, lowerLid: 0, lookX: 0, lookY: 0, brow: 0, scale: 1, mood: this.mood }
      return
    }

    if (this.follow) {
      this.action = 'none'
      const targetLid = this.baseLid()
      const targetBrow = this.mood === 'sad' ? -0.65 : 0.28
      this.pose = {
        lid: approach(this.pose.lid, targetLid, 14, dt),
        lowerLid: approach(this.pose.lowerLid, 0.04, 10, dt),
        lookX: approach(this.pose.lookX, this.follow.x, 18, dt),
        lookY: approach(this.pose.lookY, this.follow.y, 18, dt),
        brow: approach(this.pose.brow, targetBrow, 12, dt),
        scale: approach(this.pose.scale, 1.06, 10, dt),
        mood: this.mood
      }
      return
    }

    if (this.action !== 'none' && now - this.actionFrom > this.actionDur) this.action = 'none'
    if (this.action === 'none') {
      if (now > this.nextYawn) {
        this.begin('yawn', now, 1150)
        this.nextYawn = now + rand(38000, 85000)
      } else if (now > this.nextBlink) {
        this.begin('blink', now, 175)
        this.nextBlink = now + rand(2200, 5600)
      } else if (now > this.nextGlance) {
        this.glance = { x: rand(-0.68, 0.68), y: rand(-0.36, 0.32) }
        this.begin('glance', now, 1200)
        this.nextGlance = now + rand(5500, 11000)
      }
    }

    const p = this.actionProgress(now)
    let targetLid = this.baseLid()
    let targetLower = this.mood === 'speaking' ? 0.24 + Math.sin(now / 150) * 0.06 : 0
    let targetX = 0
    let targetY = this.mood === 'listening' ? -0.2 : 0
    let targetBrow = this.mood === 'sad' ? -0.75 : this.mood === 'listening' ? 0.32 : 0
    let targetScale = this.mood === 'listening' ? 1.11 : 1 + Math.sin(now / 1800) * 0.014

    let lidRate = 10
    if (this.action === 'blink') {
      targetLid = Math.max(targetLid, Math.sin(p * Math.PI))
      lidRate = 36
    } else if (this.action === 'yawn') {
      const env = Math.sin(p * Math.PI)
      targetLid = Math.max(targetLid, env * 0.72)
      targetLower = Math.max(targetLower, env * 0.26)
      targetScale *= 1 - env * 0.04
      lidRate = 12
    } else if (this.action === 'glance') {
      targetX = this.glance.x
      targetY = this.glance.y
    }

    if (this.mood === 'speaking') {
      targetY += Math.sin(now / 145) * 0.07
      targetScale += Math.abs(Math.sin(now / 190)) * 0.025
    }

    const lookRate = this.action === 'glance' ? 8.5 : 5.5
    this.pose = {
      lid: approach(this.pose.lid, targetLid, lidRate, dt),
      lowerLid: approach(this.pose.lowerLid, targetLower, 11, dt),
      lookX: approach(this.pose.lookX, targetX, lookRate, dt),
      lookY: approach(this.pose.lookY, targetY, lookRate, dt),
      brow: approach(this.pose.brow, targetBrow, 9, dt),
      scale: approach(this.pose.scale, targetScale, 8, dt),
      mood: this.mood
    }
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
    return this.mood === 'sleepy' ? 0.42 : 0
  }
}

function approach(current: number, target: number, rate: number, dt: number) {
  return current + (target - current) * (1 - Math.exp(-rate * dt))
}

function rand(min: number, max: number) {
  return min + Math.random() * (max - min)
}

function clamp(n: number) {
  return Math.max(-1, Math.min(1, n))
}
