/** 任务流节点元信息、参数中文悬浮说明、校验与内置模板。 */
import type { FlowDef, NodeSchema } from '@/api/flows'

export interface ParamHelpMeta {
  zh: string
  desc: string
  unit?: string
  advanced?: boolean
  isPoint?: boolean
}

export const NODE_TYPE_LIST = [
  { type: 'focklift', label: '货叉升降' },
  { type: 'forkextend', label: '插齿伸缩' },
  { type: 'head', label: '原地旋转' },
  { type: 'follow_back', label: '点到点/盲叉' },
  { type: 'get_pallet', label: '栈板识别取货' },
  { type: 'charge', label: '自动充电' },
  { type: 'drive', label: '定时点动' },
  { type: 'auto_drive', label: '前往点位' },
  { type: 'wait', label: '停留等待' }
] as const

export const NODE_TYPE_LABELS: Record<string, string> = Object.fromEntries(
  NODE_TYPE_LIST.map((t) => [t.type, t.label])
)

/** 按 `taskType.paramKey` 优先，其次按 `paramKey` 匹配中文悬浮说明与分组。 */
const PARAM_META_BY_TYPE: Record<string, ParamHelpMeta> = {
  'focklift.pos': {
    zh: '目标叉高',
    desc: '货叉升降目标绝对高度，需在当前车型机械行程范围内。',
    unit: 'mm'
  },
  'focklift.wait': {
    zh: '到位超时等待',
    desc: '车端等待货叉升降到位的最大时长，超时则判定失败。',
    unit: 's',
    advanced: true
  },
  'focklift.tolerance': {
    zh: '高度允许误差',
    desc: '实测叉高与目标值的允许偏差，落在该范围内视为到位。',
    unit: 'mm',
    advanced: true
  },
  'forkextend.pos': {
    zh: '目标伸缩距离',
    desc: '插齿/货叉前移目标绝对位置，0 表示完全收回，正值表示伸出。',
    unit: 'mm'
  },
  'forkextend.wait': {
    zh: '到位超时等待',
    desc: '车端等待插齿伸缩到位的最大时长。',
    unit: 's',
    advanced: true
  },
  'forkextend.tolerance': {
    zh: '伸缩允许误差',
    desc: '实测叉尺与目标值的允许偏差，落在该范围内视为到位。',
    unit: 'mm',
    advanced: true
  },
  'head.angle': {
    zh: '旋转角度',
    desc: '原地旋转的目标角度；正数为逆时针（左转），负数为顺时针（右转）。',
    unit: '°'
  },
  'head.speed': {
    zh: '旋转角速度',
    desc: '原地旋转时的最大角速度。',
    unit: '°/s',
    advanced: true
  },
  'follow_back.start_name': {
    zh: '起始点位',
    desc: '点到点或盲叉路径的起点名称（来自当前地图 PathPoint）。',
    isPoint: true
  },
  'follow_back.target_name': {
    zh: '目标点位',
    desc: '点到点或盲叉路径的终点名称（来自当前地图 PathPoint）。',
    isPoint: true
  },
  'follow_back.get_pallet': {
    zh: '是否盲叉取货',
    desc: '开启后车辆沿路径倒退进叉执行盲叉取货动作。'
  },
  'get_pallet.get_pallet': {
    zh: '取货/放货模式',
    desc: '开启为识别取货；关闭为对应放货模式。'
  },
  'get_pallet.lift_height': {
    zh: '取货后抬升高度',
    desc: '插齿到位后将栈板抬离地面的目标叉高。',
    unit: 'mm'
  },
  'get_pallet.observe_height': {
    zh: '视觉识别高度',
    desc: '相机扫描识别栈板孔位时的货叉高度。',
    unit: 'mm',
    advanced: true
  },
  'get_pallet.get_pallet_height': {
    zh: '进叉高度',
    desc: '货叉水平插入栈板孔位时的高度。',
    unit: 'mm',
    advanced: true
  },
  'get_pallet.need_extend': {
    zh: '需要伸出插齿',
    desc: '取货阶段是否伸出货叉前移机构以插入栈板。'
  },
  'get_pallet.stop_dis': {
    zh: '识别停靠距离',
    desc: '相机识别栈板前车辆保持的安全距离。',
    unit: 'mm',
    advanced: true
  },
  'get_pallet.pallet_length': {
    zh: '栈板长度',
    desc: '栈板深度尺寸，填 0 使用车端默认参数。',
    unit: 'mm',
    advanced: true
  },
  'get_pallet.pallet_x': {
    zh: '栈板 X 偏移',
    desc: '识别修正的 X 轴位置偏移量。',
    unit: 'mm',
    advanced: true
  },
  'get_pallet.pallet_y': {
    zh: '栈板 Y 偏移',
    desc: '识别修正的 Y 轴位置偏移量。',
    unit: 'mm',
    advanced: true
  },
  'get_pallet.need_check': {
    zh: '到位复检',
    desc: '进叉后是否进行额外到位检测。',
    advanced: true
  },
  'get_pallet.need_scan_barcode': {
    zh: '扫码校验',
    desc: '取货过程中是否触发条码扫描。',
    advanced: true
  },
  'charge.goal': {
    zh: '充电桩点位',
    desc: '指定充电桩名称，留空或填 auto 由车端自动匹配。',
    isPoint: true
  },
  'charge.side': {
    zh: '对接方向',
    desc: '充电对接侧别参数（默认 0）。',
    advanced: true
  },
  'charge.angle': {
    zh: '对接允许角度',
    desc: '对接充电桩时允许的最大偏航角度。',
    unit: '°',
    advanced: true
  },
  'charge.waitTime': {
    zh: '充电等待时间',
    desc: '对接完成后的稳定等待时长。',
    unit: 's',
    advanced: true
  },
  'drive.duration_s': {
    zh: '点动持续时长',
    desc: '持续发送点动指令的时间，到期后自动停止。',
    unit: 's'
  },
  'drive.trans': {
    zh: '线速度/平移量',
    desc: '前后平移速度分量，正数为前进、负数为后退。',
    unit: 'mm/s'
  },
  'drive.rot': {
    zh: '角速度/转向分量',
    desc: '左右转向分量，0 表示直行。',
    unit: 'mrad/s',
    advanced: true
  },
  'drive.speed': {
    zh: '速度倍率/基准',
    desc: '点动控制的速度档位参数。',
    advanced: true
  },
  'auto_drive.goal_name': {
    zh: '目标点位',
    desc: '自主导航前往的地图点位名称（PathPoint）。',
    isPoint: true
  },
  'wait.time': {
    zh: '停留等待时长',
    desc: '原地停留秒数（0–3600）；填 -1 表示一直等待直到操作员点击继续。',
    unit: 's'
  }
}

export function getParamHelp(taskType: string, key: string): ParamHelpMeta {
  return (
    PARAM_META_BY_TYPE[`${taskType}.${key}`] || {
      zh: key,
      desc: `参数 ${key}`
    }
  )
}

export interface LimitsRange {
  min: number
  max: number
}

export function validateNodeParams(
  taskType: string,
  params: Record<string, any>,
  schemas: Record<string, NodeSchema>,
  mapPoints: string[],
  liftLimits: LimitsRange,
  extendLimits: LimitsRange
): string[] {
  const warnings: string[] = []
  const p = params || {}
  const specMap = schemas[taskType]?.params || {}

  for (const [key, spec] of Object.entries(specMap)) {
    const val = p[key]
    if (spec.required && (val === undefined || val === null || String(val).trim() === '')) {
      const meta = getParamHelp(taskType, key)
      warnings.push(`缺少必填参数 ${key}（${meta.zh}）`)
    }
  }

  if (taskType === 'focklift' && p.pos !== undefined && p.pos !== null && p.pos !== '') {
    const v = Number(p.pos)
    if (!Number.isFinite(v) || v < liftLimits.min || v > liftLimits.max) {
      warnings.push(`pos=${p.pos} 超出货叉升降行程 (${liftLimits.min}–${liftLimits.max}mm)`)
    }
  }

  if (taskType === 'forkextend' && p.pos !== undefined && p.pos !== null && p.pos !== '') {
    const v = Number(p.pos)
    if (!Number.isFinite(v) || v < extendLimits.min || v > extendLimits.max) {
      warnings.push(`pos=${p.pos} 超出插齿伸缩行程 (${extendLimits.min}–${extendLimits.max}mm)`)
    }
  }

  if (taskType === 'wait' && p.time !== undefined && p.time !== null && p.time !== '') {
    const v = Number(p.time)
    if (!Number.isInteger(v) || (v !== -1 && (v < 0 || v > 3600))) {
      warnings.push(`time 必须为 -1 或 0–3600 的整数`)
    }
  }

  if (mapPoints.length > 0) {
    const pointSet = new Set(mapPoints)
    if (taskType === 'auto_drive' && p.goal_name && !pointSet.has(String(p.goal_name).trim())) {
      warnings.push(`点位「${p.goal_name}」不在当前地图中`)
    }
    if (taskType === 'follow_back') {
      if (p.start_name && !pointSet.has(String(p.start_name).trim())) {
        warnings.push(`起点「${p.start_name}」不在当前地图中`)
      }
      if (p.target_name && !pointSet.has(String(p.target_name).trim())) {
        warnings.push(`终点「${p.target_name}」不在当前地图中`)
      }
    }
  }

  return warnings
}

export interface FlowTemplateItem {
  id: string
  label: string
  desc: string
  build: (points: string[]) => FlowDef
}

export const FLOW_TEMPLATES: FlowTemplateItem[] = [
  {
    id: 'roundtrip_loop',
    label: '往返搬运循环',
    desc: 'A点取货 → 抬升收回 → B点放货 → 循环回A点',
    build: (pts) => {
      const pA = pts[0] || 'p1'
      const pB = pts[1] || pts[0] || 'p2'
      return {
        name: '往返搬运循环',
        entry: 'n1',
        loop: { max_iterations: 0 },
        nodes: [
          { id: 'n1', type: 'auto_drive', params: { goal_name: pA } },
          { id: 'n2', type: 'get_pallet', params: {} },
          { id: 'n3', type: 'forkextend', params: { pos: 0, wait: 20, tolerance: 5 } },
          { id: 'n4', type: 'auto_drive', params: { goal_name: pB } },
          { id: 'n5', type: 'focklift', params: { pos: 80, wait: 20, tolerance: 20 } }
        ],
        edges: [
          { from: 'n1', to: 'n2', on: 'success' },
          { from: 'n2', to: 'n3', on: 'success' },
          { from: 'n3', to: 'n4', on: 'success' },
          { from: 'n4', to: 'n5', on: 'success' },
          { from: 'n5', to: 'n1', on: 'success' }
        ]
      }
    }
  },
  {
    id: 'standard_pickup',
    label: '标准取货流程',
    desc: '前往点位 → 栈板识别取货 → 抬升 → 插齿收回',
    build: (pts) => {
      const pA = pts[0] || 'p1'
      return {
        name: '标准取货流程',
        entry: 'n1',
        nodes: [
          { id: 'n1', type: 'auto_drive', params: { goal_name: pA } },
          { id: 'n2', type: 'get_pallet', params: {} },
          { id: 'n3', type: 'focklift', params: { pos: 150, wait: 20, tolerance: 20 } },
          { id: 'n4', type: 'forkextend', params: { pos: 0, wait: 20, tolerance: 5 } }
        ],
        edges: [
          { from: 'n1', to: 'n2', on: 'success' },
          { from: 'n2', to: 'n3', on: 'success' },
          { from: 'n3', to: 'n4', on: 'success' }
        ]
      }
    }
  },
  {
    id: 'patrol_loop',
    label: '定点巡检循环（5轮）',
    desc: '点位A停留 → 点位B停留 → 循环5轮',
    build: (pts) => {
      const pA = pts[0] || 'p1'
      const pB = pts[1] || pts[0] || 'p2'
      return {
        name: '定点巡检循环',
        entry: 'n1',
        loop: { max_iterations: 5 },
        nodes: [
          { id: 'n1', type: 'auto_drive', params: { goal_name: pA } },
          { id: 'n2', type: 'wait', params: { time: 10 } },
          { id: 'n3', type: 'auto_drive', params: { goal_name: pB } },
          { id: 'n4', type: 'wait', params: { time: 10 } }
        ],
        edges: [
          { from: 'n1', to: 'n2', on: 'success' },
          { from: 'n2', to: 'n3', on: 'success' },
          { from: 'n3', to: 'n4', on: 'success' },
          { from: 'n4', to: 'n1', on: 'success' }
        ]
      }
    }
  }
]
