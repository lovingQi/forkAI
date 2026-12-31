/** 手机陀螺仪（姿态角）到叉车连续点动目标的纯数学映射与安全滤波（Step 1 沙盒预览与后续控车共用）。 */

export type ResponseCurve = 'quadratic' | 'linear'

export interface GyroTuning {
  /** 死区角度（度），绝对值小于此角度视为 0 输出 */
  deadzoneDeg: number
  /** 达到满速所需的相对倾角（度） */
  maxTiltDeg: number
  /** 响应曲线：quadratic 在小角度更细腻，linear 呈线性 */
  curve: ResponseCurve
  /** 模拟线速度上限（mm/s） */
  maxTrans: number
  /** 模拟角速度上限（对齐车端 rot_mag） */
  maxRot: number
  /** 低通滤波系数 (0, 1]，越大响应越快、抖动越明显 */
  emaAlpha: number
  /** 后退时是否反转转向符号（对齐车端 _DIRECTIONS：前进左正右负，后退左负右正） */
  invertSteerOnReverse: boolean
}

export interface ScreenTilt {
  /** 相对水平的前后倾角（度）：前倾（机头远离人）为正，后仰为负 */
  pitchDeg: number
  /** 相对水平的左右倾角（度）：右倾为正，左倾为负 */
  rollDeg: number
  /** 是否接近万向锁区（手机接近竖直，beta 接近 ±90° 时 gamma 噪声大） */
  nearGimbalLock: boolean
}

export interface GyroDriveSample {
  /** 相对零点的前后倾角（度），前倾为正 */
  deltaPitchDeg: number
  /** 相对零点的左右倾角（度），右倾为正 */
  deltaRollDeg: number
  /** 归一化前进分量 [-1, 1] */
  normForward: number
  /** 归一化右倾分量 [-1, 1]（左倾为负，右倾为正） */
  normRight: number
  /** 模拟输出线速度（mm/s），前进为正，后退为负 */
  trans: number
  /** 模拟输出角速度，左转为正（前进/原地），右转为负 */
  rot: number
  /** 死区内待命 */
  inDeadzone: boolean
  /** 人类可读的运动意图标签 */
  intentLabel: string
}

export const DEFAULT_GYRO_TUNING: GyroTuning = {
  deadzoneDeg: 6,
  maxTiltDeg: 28,
  curve: 'quadratic',
  maxTrans: 500,
  maxRot: 50,
  emaAlpha: 0.35,
  invertSteerOnReverse: true
}

export function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value))
}

/** 规范化屏幕旋转角度到 0 | 90 | 180 | 270。 */
export function normalizeScreenAngle(angle: number): 0 | 90 | 180 | 270 {
  const mod = ((Math.round(angle / 90) * 90) % 360 + 360) % 360
  if (mod === 90 || mod === 180 || mod === 270) return mod
  return 0
}

/**
 * 将浏览器 DeviceOrientationEvent 的 (beta, gamma) 转为与当前屏幕朝向一致的 (pitchDeg, rollDeg)。
 *
 * 约定：
 * - 竖屏握持（angle = 0）时，beta ≈ +45° 表示屏幕朝向自己倾斜 45°。
 * - 将手机上沿向前（远离自己）压低时，beta 减小，因此定义 pitchDeg = -beta，使“前倾”为正方向。
 * - 将手机右侧压低时，gamma 增大，因此定义 rollDeg = gamma，使“右倾”为正方向。
 */
export function orientationToScreenTilt(beta: number, gamma: number, screenAngle: number): ScreenTilt {
  const angle = normalizeScreenAngle(screenAngle)
  const nearGimbalLock = Math.abs(beta) > 84
  switch (angle) {
    case 90:
      // 逆时针横屏（顶边在左）：前倾对应 gamma 变化，右倾对应 beta 变化
      return { pitchDeg: gamma, rollDeg: beta, nearGimbalLock: Math.abs(gamma) > 84 }
    case 270:
      // 顺时针横屏（顶边在右）
      return { pitchDeg: -gamma, rollDeg: -beta, nearGimbalLock: Math.abs(gamma) > 84 }
    case 180:
      return { pitchDeg: beta, rollDeg: -gamma, nearGimbalLock }
    case 0:
    default:
      return { pitchDeg: -beta, rollDeg: gamma, nearGimbalLock }
  }
}

/** 指数滑动平均低通滤波，抑制手部高频微颤。 */
export function emaFilter(prev: number | null, next: number, alpha: number): number {
  if (prev === null || !Number.isFinite(prev)) return next
  const a = clamp(alpha, 0.05, 1)
  return prev + a * (next - prev)
}

/** 单轴带死区与响应曲线的归一化映射：输出范围 [-1, 1]。 */
export function mapAxisWithDeadzone(
  deltaDeg: number,
  deadzoneDeg: number,
  maxTiltDeg: number,
  curve: ResponseCurve
): number {
  const dz = Math.max(0, deadzoneDeg)
  const span = Math.max(4, maxTiltDeg - dz)
  const absVal = Math.abs(deltaDeg)
  if (absVal <= dz) return 0
  const linear = clamp((absVal - dz) / span, 0, 1)
  const shaped = curve === 'quadratic' ? linear * linear : linear
  return Math.sign(deltaDeg) * shaped
}

/** 将相对零点的俯仰/横滚角计算为模拟 (trans, rot) 控车目标。 */
export function computeGyroDriveSample(
  deltaPitchDeg: number,
  deltaRollDeg: number,
  tuning: GyroTuning
): GyroDriveSample {
  const normForward = mapAxisWithDeadzone(deltaPitchDeg, tuning.deadzoneDeg, tuning.maxTiltDeg, tuning.curve)
  const normRight = mapAxisWithDeadzone(deltaRollDeg, tuning.deadzoneDeg, tuning.maxTiltDeg, tuning.curve)

  const trans = Math.round(normForward * Math.max(0, tuning.maxTrans))
  // 左倾 (normRight < 0) -> 左转；前进/原地时左转为正 rot
  let rotBase = -normRight * Math.max(0, tuning.maxRot)
  if (trans < 0 && tuning.invertSteerOnReverse) {
    rotBase = -rotBase
  }
  const rot = Math.round(rotBase)
  const inDeadzone = trans === 0 && rot === 0

  let intentLabel = '死区待命'
  if (!inDeadzone) {
    // 语义按“用户想让车往哪边拐”来描述（左倾=左转，右倾=右转）
    const turnDir = normRight < 0 ? '左转' : normRight > 0 ? '右转' : ''
    if (trans > 0) {
      intentLabel = turnDir ? `前进${turnDir}` : '前进'
    } else if (trans < 0) {
      intentLabel = turnDir ? `后退${turnDir}` : '后退'
    } else {
      intentLabel = normRight < 0 ? '原地左转' : '原地右转'
    }
  }

  return {
    deltaPitchDeg,
    deltaRollDeg,
    normForward,
    normRight,
    trans,
    rot,
    inDeadzone,
    intentLabel
  }
}

/**
 * 检测姿态突变（例如手机脱手摔落、猛甩或欧拉角翻转跳变）。
 * 必须使用相邻原始倾角比较（不能用 EMA 滞后值），并设置最小角幅门槛避免手腕正常快打方向或高频微抖误触发。
 */
export function isSuddenTiltJump(
  prevPitch: number | null,
  prevRoll: number | null,
  nextPitch: number,
  nextRoll: number,
  dtMs: number,
  maxJumpDeg = 55,
  maxRateDegPerSec = 700,
  minDeltaForRateDeg = 15
): boolean {
  if (prevPitch === null || prevRoll === null) return false
  const dp = Math.abs(nextPitch - prevPitch)
  const dr = Math.abs(nextRoll - prevRoll)
  const delta = Math.hypot(dp, dr)
  if (delta >= maxJumpDeg) return true
  if (delta >= minDeltaForRateDeg && dtMs > 8 && dtMs < 500) {
    const rate = (delta / dtMs) * 1000
    if (rate >= maxRateDegPerSec) return true
  }
  return false
}
