import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import {
  DEFAULT_GYRO_TUNING,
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

type DeviceOrientationCtor = typeof DeviceOrientationEvent & {
  requestPermission?: () => Promise<'granted' | 'denied'>
}

const SIM_HEARTBEAT_MS = 100
const SIM_WATCHDOG_MS = 500

function readScreenAngle(): number {
  const so = window.screen?.orientation
  if (so && typeof so.angle === 'number') return so.angle
  const legacy = (window as unknown as { orientation?: number }).orientation
  return typeof legacy === 'number' ? legacy : 0
}

/**
 * 手机陀螺仪控车体验沙盒（Step 1：纯前端模拟，不向车端发送任何控车指令）。
 * 提供：HTTPS/权限诊断、零点标定、按住使能死人开关、姿态突变防摔保护、10Hz/500ms 看门狗仿真与无传感器拖拽模拟。
 */
export function useGyroSandbox(initialMaxTrans?: number) {
  const isSecure = ref(typeof window !== 'undefined' ? Boolean(window.isSecureContext) : false)
  const sensorState = ref<GyroSensorState>(isSecure.value ? 'idle' : 'insecure')
  const sensorHint = ref(
    isSecure.value
      ? '点击下方按钮启用手机姿态传感器（iOS 需授权弹窗）。'
      : '当前为非 HTTPS 页面，手机浏览器会屏蔽陀螺仪。请改用局域网 HTTPS（默认 :19443）访问，或开启下方模拟拖拽体验。'
  )

  const tuning = reactive<GyroTuning>({
    ...DEFAULT_GYRO_TUNING,
    maxTrans: initialMaxTrans ? Math.min(500, Math.max(100, initialMaxTrans)) : DEFAULT_GYRO_TUNING.maxTrans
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

  // 虚拟拖拽相对倾角（桌面/无传感器模式用）
  const virtualDeltaPitch = ref(0)
  const virtualDeltaRoll = ref(0)

  // 使能状态与零点标定
  const engaged = ref(false)
  const zeroPitch = ref(0)
  const zeroRoll = ref(0)
  const lastStopReason = ref('待命（按住下方使能区开始体感）')
  const faultLatched = ref(false)

  // 采样率与 10Hz/500ms 模拟遥测
  const sampleHz = ref(0)
  const simFrameCount = ref(0)
  const watchdogRemainMs = ref(0)

  let listening = false
  let noDataTimer: number | null = null
  let simTimer: number | null = null
  let lastSampleTs = 0
  let hzWindowStart = 0
  let hzCount = 0
  let prevEngagedDeadzone = true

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
    const dPitch = simulateDrag.value
      ? virtualDeltaPitch.value
      : (filteredPitch.value ?? zeroPitch.value) - zeroPitch.value
    const dRoll = simulateDrag.value
      ? virtualDeltaRoll.value
      : (filteredRoll.value ?? zeroRoll.value) - zeroRoll.value
    return computeGyroDriveSample(dPitch, dRoll, tuning)
  })

  const canEngage = computed(() => {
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

  function stopSimTicker() {
    if (simTimer !== null) {
      window.clearInterval(simTimer)
      simTimer = null
    }
    watchdogRemainMs.value = 0
  }

  function disengage(reason = '松手归零', latched = false) {
    const wasEngaged = engaged.value
    engaged.value = false
    faultLatched.value = latched
    stopSimTicker()
    virtualDeltaPitch.value = 0
    virtualDeltaRoll.value = 0
    prevEngagedDeadzone = true
    if (wasEngaged || latched) {
      lastStopReason.value = reason
      if (latched) vibrate(45)
    }
  }

  function engage() {
    if (!canEngage.value) return false
    faultLatched.value = false
    if (!simulateDrag.value) {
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
    simFrameCount.value = 0
    watchdogRemainMs.value = SIM_WATCHDOG_MS
    lastStopReason.value = simulateDrag.value ? '模拟拖拽已使能（沙盒不发控车指令）' : '已标定零点（沙盒不发控车指令）'
    vibrate(18)

    stopSimTicker()
    simTimer = window.setInterval(() => {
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
    virtualDeltaPitch.value = deltaPitchDeg
    virtualDeltaRoll.value = deltaRollDeg
  }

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

    // 突变防摔保护（仅在已使能且非虚拟拖拽时触发）
    if (engaged.value && !simulateDrag.value && shockGuardEnabled.value) {
      const dt = lastSampleTs > 0 ? now - lastSampleTs : 16
      if (isSuddenTiltJump(filteredPitch.value, filteredRoll.value, tilt.pitchDeg, tilt.rollDeg, dt)) {
        disengage('姿态突变保护触发（已急停归零，松手后可重按）', true)
      }
    }

    filteredPitch.value = emaFilter(filteredPitch.value, tilt.pitchDeg, tuning.emaAlpha)
    filteredRoll.value = emaFilter(filteredRoll.value, tilt.rollDeg, tuning.emaAlpha)
    lastSampleTs = now

    // 滑动 1s 计算采样频率 Hz
    if (hzWindowStart === 0) hzWindowStart = now
    hzCount += 1
    if (now - hzWindowStart >= 800) {
      sampleHz.value = Math.round((hzCount * 1000) / (now - hzWindowStart))
      hzWindowStart = now
      hzCount = 0
    }
  }

  function onMotion(ev: DeviceMotionEvent) {
    if (!engaged.value || simulateDrag.value || !shockGuardEnabled.value) return
    const acc = ev.acceleration
    if (!acc) return
    const ax = acc.x ?? 0
    const ay = acc.y ?? 0
    const az = acc.z ?? 0
    const mag = Math.hypot(ax, ay, az)
    if (mag > 14) {
      disengage(`剧烈冲击/脱手保护触发（${mag.toFixed(1)} m/s²，已归零）`, true)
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
      sensorHint.value = '浏览器拦截了非 HTTPS 页面的陀螺仪权限。请改用 https://<车端IP>:19443/ 访问，或开启模拟拖拽。'
      return
    }
    if (typeof window.DeviceOrientationEvent === 'undefined') {
      sensorState.value = 'unsupported'
      sensorHint.value = '当前浏览器不支持 DeviceOrientationEvent，可开启模拟拖拽体验。'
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

    detachListeners()
    window.addEventListener('deviceorientation', onOrientation)
    window.addEventListener('devicemotion', onMotion)
    listening = true
    sensorHint.value = '正在等待手机传感器数据...'

    clearNoDataTimer()
    noDataTimer = window.setTimeout(() => {
      if (sensorState.value !== 'active') {
        sensorState.value = 'no-data'
        sensorHint.value = '未收到陀螺仪数据（电脑端或无陀螺仪设备属正常现象），可开启下方“模拟拖拽”预览效果。'
      }
    }, 1200)
  }

  function onBlur() {
    disengage('页面失焦保护（已归零）')
  }
  function onHide() {
    if (document.hidden) disengage('切后台保护（已归零）')
  }
  function onOrientationChange() {
    screenAngle.value = normalizeScreenAngle(readScreenAngle())
    disengage('屏幕旋转保护（已归零）')
  }

  onMounted(() => {
    window.addEventListener('blur', onBlur)
    window.addEventListener('pagehide', onBlur)
    document.addEventListener('visibilitychange', onHide)
    window.addEventListener('orientationchange', onOrientationChange)
  })

  onBeforeUnmount(() => {
    disengage('离开页面归零')
    detachListeners()
    window.removeEventListener('blur', onBlur)
    window.removeEventListener('pagehide', onBlur)
    document.removeEventListener('visibilitychange', onHide)
    window.removeEventListener('orientationchange', onOrientationChange)
  })

  return {
    isSecure,
    sensorState,
    sensorHint,
    tuning,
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
    enableSensor,
    engage,
    disengage,
    setVirtualTilt
  }
}
