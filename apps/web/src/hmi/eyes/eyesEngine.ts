/** 待机眼睛。同一时间只做一个动作：跟手 > 心情 > 眨眼/张望/打哈欠，并带阻尼平滑插值。
 *
 * 低功耗驱动：仅在动作/跟手/说话/插值收敛期间按 20~30fps 触发回调；
 * 姿态收敛后立即停掉 requestAnimationFrame（0fps），用单次 setTimeout 等待下次眨眼/张望/打哈欠。
 */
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

const SETTLE_EPS = 0.0025
const IDLE_FRAME_MS = 50 // ~20fps：无 GPU 软渲染下流畅且大幅降低 CPU
const DRAG_FRAME_MS = 33 // ~30fps：跟手拖拽保持顺滑

export class EyesEngine {
  mood: EyeMood = 'normal'
  follow: { x: number; y: number } | null = null
  reduced = false
  pose: EyePose = { lid: 0, lowerLid: 0, lookX: 0, lookY: 0, brow: 0, scale: 1, mood: 'normal' }
  private raf = 0
  private wakeTimer = 0
  private running = false
  private lastNow = 0
  private lastEmitAt = 0
  private nextBlink = 0
  private nextGlance = 0
  private nextYawn = 0
  private action: 'none' | 'blink' | 'glance' | 'yawn' = 'none'
  private actionFrom = 0
  private actionDur = 0
  private glance = { x: 0, y: 0 }
  private onUpdate: ((pose: EyePose) => void) | null = null

  setMood(mood: EyeMood) {
    if (this.mood === mood) return
    this.mood = mood
    this.wake()
  }

  lookAt(x: number, y: number) {
    this.follow = { x: clamp(x), y: clamp(y) }
    this.wake()
  }

  clearLook() {
    if (!this.follow) return
    this.follow = null
    this.wake()
  }

  start(onUpdate?: (pose: EyePose) => void) {
    if (onUpdate) this.onUpdate = onUpdate
    if (this.running) return
    this.running = true
    const now = performance.now()
    this.lastNow = now
    this.lastEmitAt = 0
    this.nextBlink = now + rand(2200, 5600)
    this.nextGlance = now + rand(5500, 11000)
    this.nextYawn = now + rand(38000, 85000)
    this.emitPose()
    this.wake()
  }

  stop() {
    this.running = false
    if (this.raf) {
      cancelAnimationFrame(this.raf)
      this.raf = 0
    }
    if (this.wakeTimer) {
      window.clearTimeout(this.wakeTimer)
      this.wakeTimer = 0
    }
    this.onUpdate = null
  }

  private wake() {
    if (!this.running || this.raf) return
    if (this.wakeTimer) {
      window.clearTimeout(this.wakeTimer)
      this.wakeTimer = 0
    }
    this.lastNow = performance.now()
    this.raf = requestAnimationFrame(this.loop)
  }

  private scheduleIdleWake(now: number) {
    if (!this.running || this.reduced) return
    if (this.wakeTimer) {
      window.clearTimeout(this.wakeTimer)
      this.wakeTimer = 0
    }
    const nextAt = Math.min(this.nextBlink, this.nextGlance, this.nextYawn)
    const delay = Math.max(80, Math.min(60000, Math.round(nextAt - now)))
    this.wakeTimer = window.setTimeout(() => {
      this.wakeTimer = 0
      this.wake()
    }, delay)
  }

  private emitPose() {
    this.onUpdate?.(this.pose)
  }

  private loop = (t: number) => {
    this.raf = 0
    if (!this.running) return

    const minFrameMs = this.follow ? DRAG_FRAME_MS : IDLE_FRAME_MS
    if (this.lastEmitAt && t - this.lastEmitAt < minFrameMs) {
      this.raf = requestAnimationFrame(this.loop)
      return
    }
    this.lastEmitAt = t

    const keepRunning = this.step(t)
    this.emitPose()
    if (keepRunning) {
      this.raf = requestAnimationFrame(this.loop)
    } else {
      this.scheduleIdleWake(t)
    }
  }

  private step(now: number): boolean {
    const dt = Math.min(0.08, Math.max(0.001, (now - this.lastNow) / 1000))
    this.lastNow = now

    if (this.reduced) {
      this.pose = { lid: 0, lowerLid: 0, lookX: 0, lookY: 0, brow: 0, scale: 1, mood: this.mood }
      return false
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
      return true
    }

    if (this.action !== 'none' && now - this.actionFrom > this.actionDur) this.action = 'none'
    if (this.action === 'none') {
      if (now >= this.nextYawn) {
        this.begin('yawn', now, 1150)
        this.nextYawn = now + rand(38000, 85000)
      } else if (now >= this.nextBlink) {
        this.begin('blink', now, 175)
        this.nextBlink = now + rand(2200, 5600)
      } else if (now >= this.nextGlance) {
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
    let targetScale = this.mood === 'listening' ? 1.11 : 1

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
    let lid = approach(this.pose.lid, targetLid, lidRate, dt)
    let lowerLid = approach(this.pose.lowerLid, targetLower, 11, dt)
    let lookX = approach(this.pose.lookX, targetX, lookRate, dt)
    let lookY = approach(this.pose.lookY, targetY, lookRate, dt)
    let brow = approach(this.pose.brow, targetBrow, 9, dt)
    let scale = approach(this.pose.scale, targetScale, 8, dt)

    const settled =
      this.action === 'none' &&
      this.mood !== 'speaking' &&
      Math.abs(lid - targetLid) < SETTLE_EPS &&
      Math.abs(lowerLid - targetLower) < SETTLE_EPS &&
      Math.abs(lookX - targetX) < SETTLE_EPS &&
      Math.abs(lookY - targetY) < SETTLE_EPS &&
      Math.abs(brow - targetBrow) < SETTLE_EPS &&
      Math.abs(scale - targetScale) < SETTLE_EPS

    if (settled) {
      lid = targetLid
      lowerLid = targetLower
      lookX = targetX
      lookY = targetY
      brow = targetBrow
      scale = targetScale
    }

    this.pose = { lid, lowerLid, lookX, lookY, brow, scale, mood: this.mood }
    return !settled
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
