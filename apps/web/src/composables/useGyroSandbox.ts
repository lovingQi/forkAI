import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import {
  consoleDriveStop,
  consoleDriveStopKeepalive,
  consoleDriveVector,
  consoleErrorMessage,
  type GyroLimits
} from '@/api/console'
import {
  DEFAULT_GYRO_TUNING,
  clamp,
  computeGyroDriveSample,
  emaFilter,
  isSuddenTiltJump,
  normalizeScreenAngle,
  orientationToScreenTilt,
  type GyroDriveSample,
  type GyroTuning
} from './gyroDriveMath'

export type GyroSensorState =
  | 'idle'
  | 'requesting'
  | 'active'
  | 'denied'
  | 'insecure'
  | 'unsupported'
  | 'no-data'

export type GyroControlMode = 'sandbox' | 'live'

export interface UseGyroOptions {
  /** 页面速度滑块值（mm/s） */
  maxTrans?: () => number
  /** 服务端下发的陀螺仪硬限值与看门狗参数 */
  gyroLimits?: () => GyroLimits | undefined
  /** 实车模式外部门控阻断原因（非空时禁止使能，已使能则立即停车） */
  liveBlockedReason?: () => string
  /** 实车下发报错回调 */
  onLiveError?: (msg: string) => void
}

type DeviceOrientationCtor = typeof DeviceOrientationEvent & {
  requestPermission?: () => Promise<'granted' | 'denied'>
}
type DeviceMotionCtor = typeof DeviceMotionEvent & {
  requestPermission?: () => Promise<'granted' | 'denied'>
}

const SIM_HEARTBEAT_MS = 100
const SIM_WATCHDOG_MS = 500
const SENSOR_STALE_MS = 1500
const DEFAULT_GYRO_LIMITS: GyroLimits = {
  heartbeatMs: 200,
  watchdogMs: 1000,
  maxTrans: 1000,
  maxRot: 50,
  requireAvoid: true,
  allowSpinInPlace: true
}

let sessionCounter = 0

function readScreenAngle(): number {
  const so = window.screen?.orientation
  if (so && typeof so.angle === 'number') return so.angle
  const legacy = (window as unknown as { orientation?: number }).orientation
  return typeof legacy === 'number' ? legacy : 0
}

/**
 * 手机陀螺仪控车组合式逻辑（支持“沙盒演练”与“实车控制”双模式，每次进页默认沙盒）。
 * 实车模式提供：服务端握手校验、串行单在途 200ms 心跳、600ms 专属看门狗、sessionId/seq 防乱序、
 * 死区即时刹停、突变防摔保护、失焦/切后台/旋转/卸载 keepalive 停机，以及严格禁止拖拽模拟控车。
 */
export function useGyroSandbox(optionsOrMaxTrans?: number | UseGyroOptions) {
  const opts: UseGyroOptions =
    typeof optionsOrMaxTrans === 'number'
      ? { maxTrans: () => optionsOrMaxTrans }
      : optionsOrMaxTrans || {}

  const resolvedLimits = computed<GyroLimits>(() => {
    const raw = opts.gyroLimits?.()
    if (!raw) return DEFAULT_GYRO_LIMITS
    return {
      heartbeatMs: Math.max(50, Number(raw.heartbeatMs) || DEFAULT_GYRO_LIMITS.heartbeatMs),
      watchdogMs: Math.max(200, Number(raw.watchdogMs) || DEFAULT_GYRO_LIMITS.watchdogMs),
      maxTrans: Math.max(50, Number(raw.maxTrans) || DEFAULT_GYRO_LIMITS.maxTrans),
      maxRot: Math.max(5, Number(raw.maxRot) || DEFAULT_GYRO_LIMITS.maxRot),
      requireAvoid: raw.requireAvoid !== false,
      allowSpinInPlace: raw.allowSpinInPlace !== false
    }
  })

  const controlMode = ref<GyroControlMode>('sandbox')
  const isLive = computed(() => controlMode.value === 'live')

  const isSecure = ref(typeof window !== 'undefined' ? Boolean(window.isSecureContext) : false)
  const sensorState = ref<GyroSensorState>(isSecure.value ? 'idle' : 'insecure')
  const sensorHint = ref(
    isSecure.value
      ? '点击下方按钮启用手机姿态传感器（iOS 需授权弹窗）。'
      : '当前为非 HTTPS 页面，手机浏览器会屏蔽陀螺仪。请改用局域网 HTTPS（默认 :19443）访问，或先在沙盒中用模拟拖拽体验。'
  )

  const initialMax = opts.maxTrans?.()
  const tuning = reactive<GyroTuning>({
    ...DEFAULT_GYRO_TUNING,
    maxTrans:
      typeof initialMax === 'number' && Number.isFinite(initialMax)
        ? clamp(initialMax, 100, DEFAULT_GYRO_LIMITS.maxTrans)
        : DEFAULT_GYRO_TUNING.maxTrans
  })
  const shockGuardEnabled = ref(true)
  const simulateDrag = ref(false)

  // 原始与滤波姿态
  const rawBeta = ref<number | null>(null)
  const rawGamma = ref<number | null>(null)
  const rawAlpha = ref<number | null>(null)
  const screenAngle = ref<0 | 90 | 180 | 270>(normalizeScreenAngle(typeof window !== 'undefined' ? readScreenAngle() : 0))
  const nearGimbalLock = ref(false)

  const filteredPitch = ref<number | null>(null)
  const filteredRoll = ref<number | null>(null)

  // 虚拟拖拽相对倾角（仅沙盒桌面/无传感器模式用，实车模式严格禁用）
  const virtualDeltaPitch = ref(0)
  const virtualDeltaRoll = ref(0)

  // 使能状态与零点标定
  const engaged = ref(false)
  const zeroPitch = ref(0)
  const zeroRoll = ref(0)
  const lastStopReason = ref('待命（按住下方使能区开始体感）')
  const faultLatched = ref(false)

  // 采样率与帧计数/看门狗遥测
  const sampleHz = ref(0)
  const simFrameCount = ref(0)
  const liveTxCount = ref(0)
  const liveReady = ref(false)
  const liveLastApplied = ref<{ trans: number; rot: number } | null>(null)
  const watchdogRemainMs = ref(0)

  let listening = false
  let noDataTimer: number | null = null
  let tickTimer: number | null = null
  let lastSampleTs = 0
  let prevRawPitch: number | null = null
  let prevRawRoll: number | null = null
  let hzWindowStart = 0
  let hzCount = 0
  let prevEngagedDeadzone = true

  // 实车串行单在途控车状态（按次递增令牌 + AbortController，杜绝快松快按跨会话释放锁）
  let liveSessionId: string | null = null
  let liveSeq = 0
  let liveReqCounter = 0
  let liveInFlightToken: number | null = null
  let liveAbortController: AbortController | null = null
  let liveHandshakeDone = false
  let liveMovingOnServer = false

  const liveSpeedCap = computed(() => {
    const hardCap = resolvedLimits.value.maxTrans
    const sliderCap = opts.maxTrans?.()
    if (typeof sliderCap === 'number' && Number.isFinite(sliderCap) && sliderCap > 0) {
      return Math.max(50, Math.min(hardCap, sliderCap))
    }
    return hardCap
  })

  const effectiveTuning = computed<GyroTuning>(() => {
    if (!isLive.value) return tuning
    return {
      ...tuning,
      maxTrans: clamp(tuning.maxTrans, 50, liveSpeedCap.value),
      maxRot: clamp(tuning.maxRot, 5, resolvedLimits.value.maxRot)
    }
  })

  const sample = computed<GyroDriveSample>(() => {
    if (!engaged.value) {
      return {
        deltaPitchDeg: 0,
        deltaRollDeg: 0,
        normForward: 0,
        normRight: 0,
        trans: 0,
        rot: 0,
        inDeadzone: true,
        intentLabel: '未使能'
      }
    }
    const useVirtual = !isLive.value && simulateDrag.value
    const dPitch = useVirtual
      ? virtualDeltaPitch.value
      : (filteredPitch.value ?? zeroPitch.value) - zeroPitch.value
    const dRoll = useVirtual
      ? virtualDeltaRoll.value
      : (filteredRoll.value ?? zeroRoll.value) - zeroRoll.value
    const out = computeGyroDriveSample(dPitch, dRoll, effectiveTuning.value)
    if (isLive.value && !resolvedLimits.value.allowSpinInPlace && out.trans === 0 && out.rot !== 0) {
      return { ...out, rot: 0, inDeadzone: true, intentLabel: '死区待命' }
    }
    return out
  })

  const liveBlockedReason = computed(() => {
    if (!isLive.value) return ''
    const external = opts.liveBlockedReason?.() || ''
    if (external) return external
    if (sensorState.value !== 'active' || filteredPitch.value === null || filteredRoll.value === null) {
      return '请先启用真实手机陀螺仪（实车模式禁止拖拽模拟）'
    }
    return ''
  })

  const canEngage = computed(() => {
    if (isLive.value) {
      return !simulateDrag.value && !liveBlockedReason.value
    }
    if (simulateDrag.value) return true
    return sensorState.value === 'active' && filteredPitch.value !== null && filteredRoll.value !== null
  })

  function vibrate(ms: number) {
    try {
      navigator.vibrate?.(ms)
    } catch {
      /* 忽略不支持震动的浏览器 */
    }
  }

  function clearNoDataTimer() {
    if (noDataTimer !== null) {
      window.clearTimeout(noDataTimer)
      noDataTimer = null
    }
  }

  function stopTicker() {
    if (tickTimer !== null) {
      window.clearInterval(tickTimer)
      tickTimer = null
    }
    watchdogRemainMs.value = 0
  }

  function sendLiveStop(sid: string, keepalive = false) {
    if (keepalive) {
      consoleDriveStopKeepalive(sid)
      return
    }
    void consoleDriveStop(sid).catch((e: any) => {
      if (e?.response?.status && e.response.status !== 403) {
        opts.onLiveError?.(consoleErrorMessage(e))
      }
    })
  }

  function disengage(
    reason = '松手归零',
    latched = false,
    optsStop?: { keepalive?: boolean; skipRemoteStop?: boolean }
  ) {
    const wasEngaged = engaged.value
    const sid = liveSessionId
    const wasLive = isLive.value && Boolean(sid)

    engaged.value = false
    faultLatched.value = latched
    liveSessionId = null
    liveHandshakeDone = false
    liveReady.value = false
    liveMovingOnServer = false
    liveInFlightToken = null
    if (liveAbortController) {
      try {
        liveAbortController.abort()
      } catch {
        /* 忽略中止异常 */
      }
      liveAbortController = null
    }
    liveLastApplied.value = null
    stopTicker()
    virtualDeltaPitch.value = 0
    virtualDeltaRoll.value = 0
    prevEngagedDeadzone = true

    if (wasLive && sid && !optsStop?.skipRemoteStop) {
      sendLiveStop(sid, Boolean(optsStop?.keepalive))
    }
    if (wasEngaged || latched || wasLive) {
      lastStopReason.value = reason
      if (latched) vibrate(45)
    }
  }

  function setControlMode(next: GyroControlMode) {
    if (next === controlMode.value) return
    disengage(next === 'live' ? '已切入实车体感模式（待命）' : '已切回沙盒预览（不发控车指令）')
    if (next === 'live') {
      simulateDrag.value = false
      tuning.maxTrans = clamp(tuning.maxTrans, 50, liveSpeedCap.value)
      tuning.maxRot = clamp(tuning.maxRot, 5, resolvedLimits.value.maxRot)
    }
    controlMode.value = next
  }

  function isAbortError(e: any): boolean {
    return e?.code === 'ERR_CANCELED' || e?.name === 'CanceledError' || e?.name === 'AbortError'
  }

  async function sendLiveTick(sid: string) {
    if (!engaged.value || !isLive.value || liveSessionId !== sid || !liveHandshakeDone) return
    const blocked = liveBlockedReason.value
    if (blocked) {
      disengage(`安全门控停车：${blocked}`, true)
      return
    }
    // 传感器数据流鲜度保护：IMU 断流 >1500ms 立即停车，兼顾手机静止批处理节流与防冻结喂狗
    if (lastSampleTs <= 0 || performance.now() - lastSampleTs > SENSOR_STALE_MS) {
      disengage('传感器数据中断，已安全停车', true)
      return
    }
    if (liveInFlightToken !== null) return

    const s = sample.value
    if (s.trans === 0 && s.rot === 0) {
      if (!liveMovingOnServer) return
      const reqToken = ++liveReqCounter
      liveInFlightToken = reqToken
      const controller = new AbortController()
      liveAbortController = controller
      const seq = ++liveSeq
      try {
        await consoleDriveVector({ sessionId: sid, seq, trans: 0, rot: 0, start: false }, controller.signal)
        if (liveSessionId !== sid || !engaged.value) return
        liveMovingOnServer = false
        liveLastApplied.value = { trans: 0, rot: 0 }
        watchdogRemainMs.value = 0
      } catch (e: any) {
        if (isAbortError(e)) return
        if (liveSessionId === sid && engaged.value) {
          const msg = consoleErrorMessage(e)
          disengage(`死区停车异常：${msg}`, true)
          opts.onLiveError?.(msg)
        }
      } finally {
        if (liveInFlightToken === reqToken) liveInFlightToken = null
        if (liveAbortController === controller) liveAbortController = null
      }
      return
    }

    const reqToken = ++liveReqCounter
    liveInFlightToken = reqToken
    const controller = new AbortController()
    liveAbortController = controller
    const seq = ++liveSeq
    try {
      const res = await consoleDriveVector(
        {
          sessionId: sid,
          seq,
          trans: s.trans,
          rot: s.rot,
          start: false
        },
        controller.signal
      )
      if (liveSessionId !== sid || !engaged.value) return
      if (res?.ignored) {
        disengage('服务端看门狗超时或会话已失效，已安全停机（请松手重按）', true)
        return
      }
      liveMovingOnServer = true
      liveTxCount.value += 1
      liveLastApplied.value = { trans: res.trans, rot: res.rot }
      watchdogRemainMs.value = res.watchdogMs || resolvedLimits.value.watchdogMs
    } catch (e: any) {
      if (isAbortError(e)) return
      if (liveSessionId === sid && engaged.value) {
        const msg = consoleErrorMessage(e)
        disengage(`实车控车中止：${msg}`, true)
        opts.onLiveError?.(msg)
      }
    } finally {
      if (liveInFlightToken === reqToken) liveInFlightToken = null
      if (liveAbortController === controller) liveAbortController = null
    }

    // 若在途期间用户已回正到死区，立即补发一次 0 向量刹停（不等下一个 200ms 周期）
    if (
      engaged.value &&
      isLive.value &&
      liveSessionId === sid &&
      liveMovingOnServer &&
      sample.value.trans === 0 &&
      sample.value.rot === 0
    ) {
      void sendLiveTick(sid)
    }
  }

  async function runLiveHandshake(sid: string) {
    const reqToken = ++liveReqCounter
    liveInFlightToken = reqToken
    const controller = new AbortController()
    liveAbortController = controller
    const seq = ++liveSeq
    try {
      const res = await consoleDriveVector(
        {
          sessionId: sid,
          seq,
          trans: 0,
          rot: 0,
          start: true
        },
        controller.signal
      )
      if (liveSessionId !== sid || !engaged.value || !isLive.value) return
      if (res?.ignored) {
        disengage('服务端拒绝启动体感会话，请重试', true)
        return
      }
      liveHandshakeDone = true
      liveReady.value = true
      liveLastApplied.value = { trans: 0, rot: 0 }
      watchdogRemainMs.value = res.watchdogMs || resolvedLimits.value.watchdogMs
      lastStopReason.value = '实车体感已就绪（倾斜手机行驶，松手即停）'
      stopTicker()
      tickTimer = window.setInterval(() => {
        void sendLiveTick(sid)
      }, resolvedLimits.value.heartbeatMs)
    } catch (e: any) {
      if (isAbortError(e)) return
      if (liveSessionId === sid && engaged.value) {
        const msg = consoleErrorMessage(e)
        const httpRejected = Boolean(e?.response?.status && e.response.status >= 400 && e.response.status < 500)
        disengage(`实车体感被拦截：${msg}`, true, { skipRemoteStop: httpRejected })
        opts.onLiveError?.(msg)
      }
    } finally {
      if (liveInFlightToken === reqToken) liveInFlightToken = null
      if (liveAbortController === controller) liveAbortController = null
    }

    if (
      engaged.value &&
      isLive.value &&
      liveSessionId === sid &&
      liveHandshakeDone &&
      !sample.value.inDeadzone
    ) {
      void sendLiveTick(sid)
    }
  }

  function engage() {
    if (!canEngage.value) return false
    faultLatched.value = false

    const useVirtual = !isLive.value && simulateDrag.value
    if (!useVirtual) {
      if (nearGimbalLock.value) {
        lastStopReason.value = '手机接近完全竖直（接近万向锁），请放平至 20°~65° 再按住'
        vibrate(35)
        return false
      }
      zeroPitch.value = filteredPitch.value ?? 0
      zeroRoll.value = filteredRoll.value ?? 0
    } else {
      zeroPitch.value = 0
      zeroRoll.value = 0
    }

    engaged.value = true
    prevEngagedDeadzone = true
    vibrate(18)

    if (isLive.value) {
      const sid = `gyro_${Date.now()}_${++sessionCounter}`
      liveSessionId = sid
      liveSeq = 0
      liveHandshakeDone = false
      liveReady.value = false
      liveMovingOnServer = false
      liveTxCount.value = 0
      liveLastApplied.value = { trans: 0, rot: 0 }
      watchdogRemainMs.value = resolvedLimits.value.watchdogMs
      lastStopReason.value = '正在校验车端安全门控...'
      stopTicker()
      void runLiveHandshake(sid)
      return true
    }

    simFrameCount.value = 0
    watchdogRemainMs.value = SIM_WATCHDOG_MS
    lastStopReason.value = simulateDrag.value ? '模拟拖拽已使能（沙盒不发控车指令）' : '已标定零点（沙盒不发控车指令）'

    stopTicker()
    tickTimer = window.setInterval(() => {
      if (!engaged.value) return
      simFrameCount.value += 1
      watchdogRemainMs.value = SIM_WATCHDOG_MS
      const nowDz = sample.value.inDeadzone
      if (nowDz !== prevEngagedDeadzone) {
        prevEngagedDeadzone = nowDz
        vibrate(nowDz ? 8 : 14)
      }
    }, SIM_HEARTBEAT_MS)
    return true
  }

  function setVirtualTilt(deltaPitchDeg: number, deltaRollDeg: number) {
    if (isLive.value) return
    virtualDeltaPitch.value = deltaPitchDeg
    virtualDeltaRoll.value = deltaRollDeg
  }

  // 实车模式下监听死区边界切换，保证进死区即时刹停、出死区零等待响应
  watch(
    () => sample.value.inDeadzone,
    (nowDz) => {
      if (!engaged.value || !isLive.value || !liveHandshakeDone || !liveSessionId) return
      if (nowDz !== prevEngagedDeadzone) {
        prevEngagedDeadzone = nowDz
        vibrate(nowDz ? 8 : 14)
        if (liveInFlightToken === null) {
          void sendLiveTick(liveSessionId)
        }
      }
    }
  )

  // 实车模式下任何外部安全门控（急停/手动模式/关避障/货叉忙/失锁）触发时立即停车
  watch(liveBlockedReason, (reason) => {
    if (isLive.value && engaged.value && reason) {
      disengage(`安全门控停车：${reason}`, true)
    }
  })

  // 实车模式下防止意外开启模拟拖拽
  watch(simulateDrag, (val) => {
    if (val && isLive.value) {
      simulateDrag.value = false
    }
  })

  function onOrientation(ev: DeviceOrientationEvent) {
    if (ev.beta === null || ev.gamma === null) return
    const now = performance.now()
    if (sensorState.value !== 'active') {
      sensorState.value = 'active'
      sensorHint.value = '传感器已就绪：握稳手机后按住下方使能区即标定零点。'
      clearNoDataTimer()
    }

    rawBeta.value = ev.beta
    rawGamma.value = ev.gamma
    rawAlpha.value = ev.alpha
    const angle = normalizeScreenAngle(readScreenAngle())
    screenAngle.value = angle

    const tilt = orientationToScreenTilt(ev.beta, ev.gamma, angle)
    nearGimbalLock.value = tilt.nearGimbalLock

    // 实车行进中持续监测万向锁区（手机接近竖直超过 84° 立即停车，防 gamma 翻转突变）
    if (engaged.value && isLive.value && tilt.nearGimbalLock) {
      disengage('手机接近竖直（万向锁保护），已安全停车', true)
    }

    // 突变防摔保护：仅比较相邻原始倾角（禁止与滞后 EMA 值比较），并尊重用户开关
    if (engaged.value && (!simulateDrag.value || isLive.value) && shockGuardEnabled.value) {
      const dt = lastSampleTs > 0 ? now - lastSampleTs : 16
      if (isSuddenTiltJump(prevRawPitch, prevRawRoll, tilt.pitchDeg, tilt.rollDeg, dt)) {
        disengage('姿态突变保护触发（已急停归零，松手后可重按）', true)
      }
    }

    prevRawPitch = tilt.pitchDeg
    prevRawRoll = tilt.rollDeg
    filteredPitch.value = emaFilter(filteredPitch.value, tilt.pitchDeg, tuning.emaAlpha)
    filteredRoll.value = emaFilter(filteredRoll.value, tilt.rollDeg, tuning.emaAlpha)
    lastSampleTs = now

    // 滑动计算采样频率 Hz
    if (hzWindowStart === 0) hzWindowStart = now
    hzCount += 1
    if (now - hzWindowStart >= 800) {
      sampleHz.value = Math.round((hzCount * 1000) / (now - hzWindowStart))
      hzWindowStart = now
      hzCount = 0
    }
  }

  function onMotion(ev: DeviceMotionEvent) {
    if (!engaged.value || (!isLive.value && simulateDrag.value) || !shockGuardEnabled.value) return
    const acc = ev.acceleration
    if (!acc) return
    const ax = acc.x ?? 0
    const ay = acc.y ?? 0
    const az = acc.z ?? 0
    const mag = Math.hypot(ax, ay, az)
    if (mag > 28) {
      disengage(`剧烈冲击/脱手保护触发（${mag.toFixed(1)} m/s²，已停车）`, true)
    }
  }

  function detachListeners() {
    if (!listening) return
    window.removeEventListener('deviceorientation', onOrientation)
    window.removeEventListener('devicemotion', onMotion)
    listening = false
    clearNoDataTimer()
  }

  async function enableSensor() {
    isSecure.value = Boolean(window.isSecureContext)
    if (!isSecure.value) {
      sensorState.value = 'insecure'
      sensorHint.value = '浏览器拦截了非 HTTPS 页面的陀螺仪权限。请改用 https://<车端IP>:19443/ 访问，或先在沙盒用模拟拖拽体验。'
      return
    }
    if (typeof window.DeviceOrientationEvent === 'undefined') {
      sensorState.value = 'unsupported'
      sensorHint.value = '当前浏览器不支持 DeviceOrientationEvent（实车模式需要手机真实陀螺仪）。'
      return
    }

    sensorState.value = 'requesting'
    const Ctor = window.DeviceOrientationEvent as DeviceOrientationCtor
    if (typeof Ctor.requestPermission === 'function') {
      try {
        const res = await Ctor.requestPermission()
        if (res !== 'granted') {
          sensorState.value = 'denied'
          sensorHint.value = '系统拒绝了运动与方向访问权限，请在浏览器网站设置中允许后重试。'
          return
        }
      } catch {
        sensorState.value = 'denied'
        sensorHint.value = '请求传感器权限失败（iOS 需通过用户直接点击按钮触发）。'
        return
      }
    }
    // iOS Safari 同步申请 DeviceMotion 权限，确保脱手冲击保护生效
    if (typeof window.DeviceMotionEvent !== 'undefined') {
      const MotionCtor = window.DeviceMotionEvent as DeviceMotionCtor
      if (typeof MotionCtor.requestPermission === 'function') {
        try {
          await MotionCtor.requestPermission()
        } catch {
          /* 降级：保留姿态突变保护，不阻断陀螺仪启动 */
        }
      }
    }

    detachListeners()
    window.addEventListener('deviceorientation', onOrientation)
    window.addEventListener('devicemotion', onMotion)
    listening = true
    sensorHint.value = '正在等待手机传感器数据...'

    clearNoDataTimer()
    noDataTimer = window.setTimeout(() => {
      if (sensorState.value !== 'active') {
        sensorState.value = 'no-data'
        sensorHint.value = '未收到陀螺仪数据（电脑端或无陀螺仪设备属正常现象；实车控制请在手机 HTTPS 页面使用）。'
      }
    }, 1200)
  }

  function onBlur() {
    disengage('页面失焦保护（已停车）')
  }
  function onPageHide() {
    disengage('页面关闭保护（已停车）', false, { keepalive: true })
  }
  function onHide() {
    if (document.hidden) disengage('切后台保护（已停车）', false, { keepalive: true })
  }
  function onOrientationChange() {
    screenAngle.value = normalizeScreenAngle(readScreenAngle())
    disengage('屏幕旋转保护（已停车）')
  }

  onMounted(() => {
    window.addEventListener('blur', onBlur)
    window.addEventListener('pagehide', onPageHide)
    document.addEventListener('visibilitychange', onHide)
    window.addEventListener('orientationchange', onOrientationChange)
  })

  onBeforeUnmount(() => {
    disengage('离开页面停车', false, { keepalive: true })
    detachListeners()
    window.removeEventListener('blur', onBlur)
    window.removeEventListener('pagehide', onPageHide)
    document.removeEventListener('visibilitychange', onHide)
    window.removeEventListener('orientationchange', onOrientationChange)
  })

  return {
    controlMode,
    isLive,
    resolvedLimits,
    liveSpeedCap,
    liveBlockedReason,
    liveTxCount,
    liveReady,
    liveLastApplied,
    isSecure,
    sensorState,
    sensorHint,
    tuning,
    effectiveTuning,
    shockGuardEnabled,
    simulateDrag,
    rawBeta,
    rawGamma,
    rawAlpha,
    screenAngle,
    nearGimbalLock,
    filteredPitch,
    filteredRoll,
    engaged,
    lastStopReason,
    faultLatched,
    sampleHz,
    simFrameCount,
    watchdogRemainMs,
    sample,
    canEngage,
    setControlMode,
    enableSensor,
    engage,
    disengage,
    setVirtualTilt
  }
}
