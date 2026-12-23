/**
 * Traverse 3D / 2D 定位状态统一判读与展示口径（车载屏 HMI + 后台调试屏共用）。
 *
 * 对齐文档：Traverse-3D-Status.md §03–04，以及已批准的产品口径：
 * - 定位正常（TRACKING 且健康无报错、无定位丢失/低分）→ 仅简显「定位成功」（showDetail=false）
 * - 地图加载中 / 等待定位输出（无地图错误）→ 简显「定位中」（showDetail=false）
 * - 其余阶段（WAITING_SENSORS / WAITING_MAP / WAITING_INITIAL_POSE / ERROR）、
 *   服务不可用（显示「定位状态未知」+ 上次成功查询时间，绝不伪造 ERROR）或降级/丢失 → 展开具体阶段与异常说明（showDetail=true）
 */

import type { LocalizationStateSnapshot } from '@/stores/robot'
import { extractMapDirName, isLocScoreLow, normalizeLocScorePct } from '@/utils/telemetry'

export interface LocalizationPhaseMeta {
  code: number
  name: string
  label: string
  suggestion: string
}

export const LOC3D_PHASE_META: Record<number, LocalizationPhaseMeta> = {
  0: {
    code: 0,
    name: 'WAITING_SENSORS',
    label: '等待传感器',
    suggestion: '检查点云和里程计输入。'
  },
  1: {
    code: 1,
    name: 'LOADING_MAP',
    label: '地图加载中',
    suggestion: '等待完成，避免重复切图或发送初始位姿。'
  },
  2: {
    code: 2,
    name: 'WAITING_MAP',
    label: '等待地图',
    suggestion: '检查地图索引、资源和加载错误。'
  },
  3: {
    code: 3,
    name: 'WAITING_INITIAL_POSE',
    label: '等待初始位姿',
    suggestion: '请设置初始位姿，或使用一键自动定位校准。'
  },
  4: {
    code: 4,
    name: 'INITIALIZING',
    label: '等待定位输出',
    suggestion: '持续查询，长时间未恢复时检查诊断。'
  },
  5: {
    code: 5,
    name: 'TRACKING',
    label: '定位跟踪中',
    suggestion: '显示当前地图，定位质量另行判断。'
  },
  100: {
    code: 100,
    name: 'ERROR',
    label: '定位异常 (ERROR)',
    suggestion: '请排查定位节点日志与传感器/地图输入。'
  }
}

export type LocalizationKind = 'ok' | 'loading' | 'anomaly' | 'offline'
export type LocalizationTone = 'ok' | 'warn' | 'danger' | 'muted'

export interface LocalizationStatusSummary {
  kind: LocalizationKind
  tone: LocalizationTone
  /** 正常或加载中显示极简词（定位成功 / 定位中）；异常时显示简短告警标签 */
  shortLabel: string
  /** 是否应展开具体阶段与异常说明（仅异常态为 true） */
  showDetail: boolean
  /** 异常或诊断用具体阶段名 */
  stageLabel: string
  /** 异常说明（包含 detail / lastMapError / 传感器缺失 / 上次成功时间） */
  reason: string
  /** 对应处理建议 */
  suggestion: string
  /** 最近一次成功查询定位状态的时间文本 */
  lastSuccessText: string
  /** 当前 3D 活动工程名（取自 active_map_name） */
  activeMapName: string
  /** 当前 3D 活动地图目录名（取自 active_map_path） */
  activeMapDir: string
  phaseCode: number | null
  phaseName: string
  /** 当前是否适合展示一键自动定位校准入口 */
  canAutoLocalize: boolean
  /** 是否处于禁止触发自动重定位的阶段（如 LOADING_MAP / ERROR / WAITING_MAP / WAITING_SENSORS） */
  blockAutoLocalizeReason: string
}

export function formatLocTimestamp(ms?: number | null): string {
  if (!ms || !Number.isFinite(ms) || ms <= 0) return '暂无成功记录'
  const d = new Date(ms)
  if (Number.isNaN(d.getTime())) return '暂无成功记录'
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

function resolvePhaseCode(loc: LocalizationStateSnapshot): number {
  // 对齐 Traverse-3D-Status.md §04：界面逻辑优先采用数值 phase（uint8）
  if (Number.isInteger(loc.phase) && Object.prototype.hasOwnProperty.call(LOC3D_PHASE_META, loc.phase)) {
    return loc.phase
  }
  if (loc.phaseName) {
    switch (loc.phaseName) {
      case 'WAITING_SENSORS':
        return 0
      case 'LOADING_MAP':
        return 1
      case 'WAITING_MAP':
        return 2
      case 'WAITING_INITIAL_POSE':
        return 3
      case 'INITIALIZING':
        return 4
      case 'TRACKING':
        return 5
      case 'ERROR':
        return 100
    }
  }
  return Number.isFinite(loc.phase) ? loc.phase : -1
}

export interface EvaluateLocalizationInput {
  connected: boolean
  localizationMode: '' | '2d' | '3d'
  localizationState: LocalizationStateSnapshot | null
  lastSuccessAtMs?: number
  score?: number | null
  alarm?: string
}

export function evaluateLocalizationStatus(input: EvaluateLocalizationInput): LocalizationStatusSummary {
  const { connected, localizationMode, localizationState: loc, lastSuccessAtMs = 0, score, alarm = '' } = input
  const scorePct = normalizeLocScorePct(score)
  const scoreLow = isLocScoreLow(score)
  // 严禁在 available=false 时读取当次失败查询的 updatedAtMs 伪造「上次成功查询时间」
  const effectiveSuccessMs = loc?.available ? (loc.updatedAtMs > 0 ? loc.updatedAtMs : lastSuccessAtMs) : lastSuccessAtMs
  const lastSuccessText = formatLocTimestamp(effectiveSuccessMs)
  const activeMapName = loc?.activeMapName || ''
  const activeMapDir = extractMapDirName(loc?.activeMapPath)

  if (!connected) {
    return {
      kind: 'offline',
      tone: 'muted',
      shortLabel: '未连接',
      showDetail: false,
      stageLabel: '车端离线',
      reason: '',
      suggestion: '',
      lastSuccessText,
      activeMapName,
      activeMapDir,
      phaseCode: null,
      phaseName: '',
      canAutoLocalize: false,
      blockAutoLocalizeReason: '车端离线，无法自动定位'
    }
  }

  // WS 初连尚末收到 localization_mode 且无 localizationState 时避免闪显「定位成功」
  const effectiveMode = localizationMode || (loc !== null ? '3d' : '')
  if (!effectiveMode && alarm !== 'lost' && !scoreLow) {
    return {
      kind: 'loading',
      tone: 'muted',
      shortLabel: '定位中',
      showDetail: false,
      stageLabel: '正在同步定位模式',
      reason: '',
      suggestion: '',
      lastSuccessText,
      activeMapName,
      activeMapDir,
      phaseCode: null,
      phaseName: '',
      canAutoLocalize: false,
      blockAutoLocalizeReason: '正在同步车端定位模式，请稍候'
    }
  }

  // ---- 3D 定位模式（Traverse-3D-Status.md §03–04）----
  if (effectiveMode === '3d') {
    if (!loc || !loc.available) {
      return {
        kind: 'anomaly',
        tone: 'warn',
        shortLabel: '定位状态未知',
        showDetail: true,
        stageLabel: '定位状态未知',
        reason: `3D 定位状态服务不可用（上次成功查询：${lastSuccessText}）`,
        suggestion: '检查定位节点 /locator_ros/get_localization_state 是否运行正常。',
        lastSuccessText,
        activeMapName,
        activeMapDir,
        phaseCode: null,
        phaseName: '',
        canAutoLocalize: false,
        blockAutoLocalizeReason: '3D 定位状态服务不可用，暂不可自动定位'
      }
    }

    const code = resolvePhaseCode(loc)
    const meta = LOC3D_PHASE_META[code]
    const phaseName = loc.phaseName || meta?.name || `PHASE_${code}`

    // 仅当节点返回 phase=100 才显示 ERROR
    if (code === 100) {
      const detail = loc.detail || loc.lastMapError || '定位节点报告内部异常'
      return {
        kind: 'anomaly',
        tone: 'danger',
        shortLabel: '定位异常',
        showDetail: true,
        stageLabel: '定位异常 (ERROR)',
        reason: detail,
        suggestion: meta.suggestion,
        lastSuccessText,
        activeMapName,
        activeMapDir,
        phaseCode: 100,
        phaseName: 'ERROR',
        canAutoLocalize: false,
        blockAutoLocalizeReason: '3D 定位节点处于 ERROR 状态，请先排查定位节点'
      }
    }

    // 1: LOADING_MAP（或 switchState=loading）→ 无报错简显「定位中」
    if (code === 1 || loc.mapLoading || loc.switchState === 'loading') {
      if (loc.lastMapError) {
        return {
          kind: 'anomaly',
          tone: 'danger',
          shortLabel: '地图加载异常',
          showDetail: true,
          stageLabel: '地图加载中 · 存在报错',
          reason: loc.lastMapError,
          suggestion: '等待本次加载结束并检查地图包与点云资源。',
          lastSuccessText,
          activeMapName,
          activeMapDir,
          phaseCode: 1,
          phaseName: 'LOADING_MAP',
          canAutoLocalize: false,
          blockAutoLocalizeReason: '3D 地图正在加载中，请等待加载完成后再执行自动定位'
        }
      }
      return {
        kind: 'loading',
        tone: 'warn',
        shortLabel: '定位中',
        showDetail: false,
        stageLabel: '地图加载中',
        reason: loc.detail || '',
        suggestion: LOC3D_PHASE_META[1].suggestion,
        lastSuccessText,
        activeMapName,
        activeMapDir,
        phaseCode: 1,
        phaseName: 'LOADING_MAP',
        canAutoLocalize: false,
        blockAutoLocalizeReason: '3D 地图正在加载中，请等待加载完成后再执行自动定位'
      }
    }

    // 4: INITIALIZING → 无报错简显「定位中」
    if (code === 4) {
      if (loc.lastMapError) {
        return {
          kind: 'anomaly',
          tone: 'warn',
          shortLabel: '定位异常',
          showDetail: true,
          stageLabel: '等待定位输出 · 存在地图错误',
          reason: loc.lastMapError,
          suggestion: '请排查最近一次地图加载错误并检查定位诊断。',
          lastSuccessText,
          activeMapName,
          activeMapDir,
          phaseCode: 4,
          phaseName: 'INITIALIZING',
          canAutoLocalize: true,
          blockAutoLocalizeReason: ''
        }
      }
      return {
        kind: 'loading',
        tone: 'warn',
        shortLabel: '定位中',
        showDetail: false,
        stageLabel: '等待定位输出',
        reason: loc.detail || '',
        suggestion: LOC3D_PHASE_META[4].suggestion,
        lastSuccessText,
        activeMapName,
        activeMapDir,
        phaseCode: 4,
        phaseName: 'INITIALIZING',
        canAutoLocalize: true,
        blockAutoLocalizeReason: ''
      }
    }

    // 0: WAITING_SENSORS
    if (code === 0) {
      const missing: string[] = []
      if (!loc.scanSeen) missing.push('未收到点云')
      if (!loc.odomAvailable) missing.push('未收到里程计')
      const base = missing.length ? missing.join('、') : '等待传感器输入就绪'
      const reason = loc.detail ? `${base}（${loc.detail}）` : base
      return {
        kind: 'anomaly',
        tone: 'warn',
        shortLabel: '等待传感器',
        showDetail: true,
        stageLabel: '等待传感器 (WAITING_SENSORS)',
        reason,
        suggestion: LOC3D_PHASE_META[0].suggestion,
        lastSuccessText,
        activeMapName,
        activeMapDir,
        phaseCode: 0,
        phaseName: 'WAITING_SENSORS',
        canAutoLocalize: false,
        blockAutoLocalizeReason: '传感器输入未就绪，请先检查点云和里程计'
      }
    }

    // 2: WAITING_MAP
    if (code === 2) {
      const reason = loc.lastMapError || loc.detail || '当前无可用 3D 定位地图'
      return {
        kind: 'anomaly',
        tone: 'warn',
        shortLabel: '等待地图',
        showDetail: true,
        stageLabel: '等待地图 (WAITING_MAP)',
        reason,
        suggestion: LOC3D_PHASE_META[2].suggestion,
        lastSuccessText,
        activeMapName,
        activeMapDir,
        phaseCode: 2,
        phaseName: 'WAITING_MAP',
        canAutoLocalize: false,
        blockAutoLocalizeReason: '3D 地图尚未就绪，请先切换或加载有效地图'
      }
    }

    // 3: WAITING_INITIAL_POSE
    if (code === 3) {
      const reason = loc.detail || '地图已加载就绪，尚未设置初始位姿'
      return {
        kind: 'anomaly',
        tone: 'warn',
        shortLabel: '等待初始位姿',
        showDetail: true,
        stageLabel: '等待初始位姿 (WAITING_INITIAL_POSE)',
        reason,
        suggestion: LOC3D_PHASE_META[3].suggestion,
        lastSuccessText,
        activeMapName,
        activeMapDir,
        phaseCode: 3,
        phaseName: 'WAITING_INITIAL_POSE',
        canAutoLocalize: true,
        blockAutoLocalizeReason: ''
      }
    }

    // 5: TRACKING — 仅当健康无报错且未丢失/降级才简显「定位成功」
    if (code === 5) {
      if (alarm === 'lost') {
        return {
          kind: 'anomaly',
          tone: 'danger',
          shortLabel: '定位丢失',
          showDetail: true,
          stageLabel: '定位丢失（TRACKING 期间告警）',
          reason: loc.detail ? `车端报告定位已丢失（${loc.detail}）` : '车端报告定位已丢失',
          suggestion: '请点击「一键自动定位」或在地图上手动重定位。',
          lastSuccessText,
          activeMapName,
          activeMapDir,
          phaseCode: 5,
          phaseName: 'TRACKING',
          canAutoLocalize: true,
          blockAutoLocalizeReason: ''
        }
      }
      if (loc.lastMapError) {
        return {
          kind: 'anomaly',
          tone: 'warn',
          shortLabel: '地图加载报错',
          showDetail: true,
          stageLabel: '定位跟踪中 · 存在地图加载错误',
          reason: loc.lastMapError,
          suggestion: '当前仍沿用旧图跟踪，请排查最近一次切图失败原因。',
          lastSuccessText,
          activeMapName,
          activeMapDir,
          phaseCode: 5,
          phaseName: 'TRACKING',
          canAutoLocalize: true,
          blockAutoLocalizeReason: ''
        }
      }
      if (!loc.healthAvailable) {
        return {
          kind: 'anomaly',
          tone: 'warn',
          shortLabel: '定位诊断异常',
          showDetail: true,
          stageLabel: '定位降级（诊断超时）',
          reason: loc.detail
            ? `定位诊断超过 1 秒未更新（health_available=false；${loc.detail}）`
            : '定位诊断输出超过 1 秒未更新（health_available=false），定位可能已降级或丢失',
          suggestion: '请检查雷达遮挡或重新定位，确认恢复后再发车。',
          lastSuccessText,
          activeMapName,
          activeMapDir,
          phaseCode: 5,
          phaseName: 'TRACKING',
          canAutoLocalize: true,
          blockAutoLocalizeReason: ''
        }
      }
      if (scoreLow) {
        return {
          kind: 'anomaly',
          tone: 'warn',
          shortLabel: '定位分偏低',
          showDetail: true,
          stageLabel: '定位降级（匹配分偏低）',
          reason: `当前定位分 ${scorePct}%（低于 60%）`,
          suggestion: '请检查雷达是否遮挡，必要时执行一键自动定位或手动重定位。',
          lastSuccessText,
          activeMapName,
          activeMapDir,
          phaseCode: 5,
          phaseName: 'TRACKING',
          canAutoLocalize: true,
          blockAutoLocalizeReason: ''
        }
      }
      return {
        kind: 'ok',
        tone: 'ok',
        shortLabel: '定位成功',
        showDetail: false,
        stageLabel: '定位成功',
        reason: '',
        suggestion: '',
        lastSuccessText,
        activeMapName,
        activeMapDir,
        phaseCode: 5,
        phaseName: 'TRACKING',
        canAutoLocalize: true,
        blockAutoLocalizeReason: ''
      }
    }

    // 兜底未知阶段
    return {
      kind: 'anomaly',
      tone: 'warn',
      shortLabel: '状态异常',
      showDetail: true,
      stageLabel: phaseName,
      reason: loc.detail || `收到未识别定位阶段（phase=${code}）`,
      suggestion: '请检查 3D 定位节点版本与状态输出。',
      lastSuccessText,
      activeMapName,
      activeMapDir,
      phaseCode: code,
      phaseName,
      canAutoLocalize: false,
      blockAutoLocalizeReason: '3D 定位处于未知阶段，暂不可自动定位'
    }
  }

  // ---- 2D 定位模式 ----
  if (alarm === 'lost') {
    return {
      kind: 'anomaly',
      tone: 'danger',
      shortLabel: '定位丢失',
      showDetail: true,
      stageLabel: '定位丢失',
      reason: '车端报告 2D 定位已丢失',
      suggestion: '请点击「一键自动定位」或在地图上手动重定位。',
      lastSuccessText,
      activeMapName: '',
      activeMapDir: '',
      phaseCode: null,
      phaseName: '',
      canAutoLocalize: true,
      blockAutoLocalizeReason: ''
    }
  }
  if (scoreLow) {
    return {
      kind: 'anomaly',
      tone: 'warn',
      shortLabel: '定位分偏低',
      showDetail: true,
      stageLabel: '定位降级（匹配分偏低）',
      reason: `当前定位分 ${scorePct}%（低于 60%）`,
      suggestion: '请检查主激光是否遮挡，必要时执行一键自动定位。',
      lastSuccessText,
      activeMapName: '',
      activeMapDir: '',
      phaseCode: null,
      phaseName: '',
      canAutoLocalize: true,
      blockAutoLocalizeReason: ''
    }
  }
  return {
    kind: 'ok',
    tone: 'ok',
    shortLabel: '定位成功',
    showDetail: false,
    stageLabel: '定位成功',
    reason: '',
    suggestion: '',
    lastSuccessText,
    activeMapName: '',
    activeMapDir: '',
    phaseCode: null,
    phaseName: '',
    canAutoLocalize: true,
    blockAutoLocalizeReason: ''
  }
}
