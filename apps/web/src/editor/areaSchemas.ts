export type AreaFieldKind = 'number' | 'int' | 'boolean' | 'string'

export type AreaFieldDef = {
  key: string
  label: string
  kind: AreaFieldKind
  defaultValue: number | boolean | string
  unit?: string
  min?: number
  max?: number
  step?: number
  placeholder?: string
  hint?: string
}

export type AreaPreset = {
  label: string
  values: Record<string, number | boolean | string>
}

export type AreaNameCodec = 'none' | 'vel' | 'avoid-hash' | 'io-triple' | 'turntable-angle'

export type AreaSchema = {
  group: string
  description: string
  /** jarvis-fork 按 name 查表，要求非空且同组唯一 */
  requiresUniqueName?: boolean
  nameCodec?: AreaNameCodec
  fields: AreaFieldDef[]
  presets?: AreaPreset[]
}

/**
 * 与车端 jarvis-fork 源码严格对齐的区域专属参数定义：
 * - AvoidFixArea:     ext/grm_ext/src/base/JClearance.cpp (L95-103, L211-218)
 * - AvoidArea:        ext/grm_ext/src/base/JClearance.cpp (L236-256)
 * - LaserShrinkArea:  ext/bot/src/action/JActSecure.cpp (L2245-2330)
 * - IOSheildArea:     ext/grm_ext/src/base/JObs.cpp (L299-345) & src/device/mg_robot_ros_forklift.cpp (L403-404)
 * - OutPalletArea:    ext/grm_ext/src/base/JObs.cpp (L670-715)
 * - VelLimitArea:     src/mode/fork/JActFltGoto.cpp (L723-731) & src/action/JActFltBackGoto.cpp (L779-789)
 * - DetourArea:       src/action/JActFltBackGoto.cpp (L2080-2085)
 * - DevComArea:       params/map/weiron.json (devType / devParams)
 * - IOArea / FrozenIOArea / VIOArea / Door: ext/bot/src/service/info/JInfoIO.cpp (L259-455)
 * - TurntableArea:    src/action/JActGoto_.cpp (L1312-1325)
 */
export const AREA_SCHEMAS: Record<string, AreaSchema> = {
  AvoidFixArea: {
    group: 'AvoidFixArea',
    requiresUniqueName: true,
    description:
      '进入该区域后按以下避障距离与速度档覆盖全局避障参数（路由避障优先）。车端按名称索引，名称须非空且唯一。',
    fields: [
      { key: 'clearance_fast_vel', label: '快速速度', kind: 'number', defaultValue: 700, unit: 'mm/s', min: 0, max: 5000, step: 50 },
      { key: 'clearance_slow_vel', label: '慢速速度', kind: 'number', defaultValue: 100, unit: 'mm/s', min: 0, max: 500, step: 10 },
      { key: 'clearance_front_min', label: '前向最小避障', kind: 'number', defaultValue: 100, unit: 'mm', min: -10000, max: 5000, step: 10 },
      { key: 'clearance_front_max', label: '前向最大避障', kind: 'number', defaultValue: 3000, unit: 'mm', min: 0, max: 10000, step: 50 },
      { key: 'clearance_back_min', label: '后向最小避障', kind: 'number', defaultValue: 100, unit: 'mm', min: -10000, max: 5000, step: 10 },
      { key: 'clearance_back_max', label: '后向最大避障', kind: 'number', defaultValue: 3000, unit: 'mm', min: 0, max: 10000, step: 50 },
      { key: 'clearance_side_min', label: '侧向最小避障', kind: 'number', defaultValue: 0, unit: 'mm', min: -10000, max: 5000, step: 10 },
      { key: 'clearance_side_max', label: '侧向最大避障', kind: 'number', defaultValue: 100, unit: 'mm', min: 0, max: 10000, step: 10 }
    ],
    presets: [
      {
        label: '默认安全',
        values: {
          clearance_fast_vel: 700,
          clearance_slow_vel: 100,
          clearance_front_min: 100,
          clearance_front_max: 3000,
          clearance_back_min: 100,
          clearance_back_max: 3000,
          clearance_side_min: 0,
          clearance_side_max: 100
        }
      },
      {
        label: '窄通道收缩',
        values: {
          clearance_fast_vel: 400,
          clearance_slow_vel: 100,
          clearance_front_min: 50,
          clearance_front_max: 800,
          clearance_back_min: 50,
          clearance_back_max: 800,
          clearance_side_min: 0,
          clearance_side_max: 50
        }
      },
      {
        label: '最小距离(0)',
        values: {
          clearance_fast_vel: 0,
          clearance_slow_vel: 0,
          clearance_front_min: 0,
          clearance_front_max: 100,
          clearance_back_min: 0,
          clearance_back_max: 100,
          clearance_side_min: 0,
          clearance_side_max: 50
        }
      }
    ]
  },

  LaserShrinkArea: {
    group: 'LaserShrinkArea',
    requiresUniqueName: true,
    description:
      '进入区域后关闭前上雷达，并按左右限角 (°) 收缩左右侧激光避障视野。车端按名称索引，名称须非空且唯一。',
    fields: [
      { key: 'left_laser_left_limit', label: '左雷达左限角', kind: 'number', defaultValue: -100, unit: '°', min: -180, max: 180, step: 5 },
      { key: 'left_laser_right_limit', label: '左雷达右限角', kind: 'number', defaultValue: 100, unit: '°', min: -180, max: 180, step: 5 },
      { key: 'right_laser_left_limit', label: '右雷达左限角', kind: 'number', defaultValue: -100, unit: '°', min: -180, max: 180, step: 5 },
      { key: 'right_laser_right_limit', label: '右雷达右限角', kind: 'number', defaultValue: 100, unit: '°', min: -180, max: 180, step: 5 }
    ],
    presets: [
      {
        label: '默认 (-100°~100°)',
        values: {
          left_laser_left_limit: -100,
          left_laser_right_limit: 100,
          right_laser_left_limit: -100,
          right_laser_right_limit: 100
        }
      },
      {
        label: '取货单侧收缩 (-70°~100°)',
        values: {
          left_laser_left_limit: -70,
          left_laser_right_limit: 100,
          right_laser_left_limit: -70,
          right_laser_right_limit: 100
        }
      }
    ]
  },

  IOSheildArea: {
    group: 'IOSheildArea',
    requiresUniqueName: true,
    description:
      '进入区域后屏蔽指定编号的避障 IO（需车端启用 fork_area.disable_io_in_iosheild）。格式 io_<1~32>_disable；常用：IO21=右避障，IO28=左避障。',
    fields: [
      { key: 'io_number_1', label: 'IO 屏蔽槽 1', kind: 'string', defaultValue: '', placeholder: '例如 io_21_disable' },
      { key: 'io_number_2', label: 'IO 屏蔽槽 2', kind: 'string', defaultValue: '', placeholder: '例如 io_28_disable' },
      { key: 'io_number_3', label: 'IO 屏蔽槽 3', kind: 'string', defaultValue: '', placeholder: '留空不屏蔽' },
      { key: 'io_number_4', label: 'IO 屏蔽槽 4', kind: 'string', defaultValue: '', placeholder: '留空不屏蔽' }
    ]
  },

  OutPalletArea: {
    group: 'OutPalletArea',
    requiresUniqueName: true,
    description:
      '进入出货/叉货区后在车体坐标系内忽略 [x-l_r, x+l_f] × [y-w_l, y+w_r] 范围障碍（l_r 自动叠加货叉前伸量），并可选开启后雷达收缩。',
    fields: [
      { key: 'x', label: '忽略框中心 X', kind: 'int', defaultValue: 0, unit: 'mm', step: 50 },
      { key: 'y', label: '忽略框中心 Y', kind: 'int', defaultValue: 0, unit: 'mm', step: 50 },
      { key: 'l_f', label: '前伸长度 l_f', kind: 'int', defaultValue: 1000, unit: 'mm', min: 0, max: 5000, step: 50 },
      { key: 'l_r', label: '后伸长度 l_r', kind: 'int', defaultValue: 1200, unit: 'mm', min: 0, max: 5000, step: 50 },
      { key: 'w_l', label: '左侧宽度 w_l', kind: 'int', defaultValue: 550, unit: 'mm', min: 0, max: 3000, step: 25 },
      { key: 'w_r', label: '右侧宽度 w_r', kind: 'int', defaultValue: 550, unit: 'mm', min: 0, max: 3000, step: 25 },
      { key: 'back_laser_shrink', label: '开启后雷达收缩 (back_laser_shrink)', kind: 'boolean', defaultValue: false }
    ]
  },

  VelLimitArea: {
    group: 'VelLimitArea',
    nameCodec: 'vel',
    description:
      '车端运行按区域名称「V<速度mm/s>」（如 V500，且不含字母 R）限速；修改下方限速值将同步更新 vel 字段与 V<速度> 名称。',
    fields: []
  },

  AvoidArea: {
    group: 'AvoidArea',
    nameCodec: 'avoid-hash',
    description:
      '旧版避障区：车端从区域名称解析 #F<前>#B<后>#S<侧>（mm，负值表示收缩），例如 F-300#B-200#S-200。',
    fields: []
  },

  DetourArea: {
    group: 'DetourArea',
    description: '前向行驶遇障时启用绕行局部规划；遇障持续超过等待时间后开始绕行。',
    fields: [
      { key: 'wait_time_ms', label: '绕行触发等待时间', kind: 'int', defaultValue: 30000, unit: 'ms', min: 0, max: 600000, step: 1000 }
    ]
  },

  DevComArea: {
    group: 'DevComArea',
    requiresUniqueName: true,
    description: '设备通信区：进入区域时触发与外部设备（卷帘门/提升机/产线等）的联动参数。',
    fields: [
      { key: 'devType', label: '设备类型 (devType)', kind: 'string', defaultValue: '', placeholder: '例如 door / elevator' },
      { key: 'devParams', label: '设备参数 (devParams)', kind: 'string', defaultValue: '', placeholder: '设备编号或扩展参数' }
    ]
  },

  IOArea: {
    group: 'IOArea',
    nameCodec: 'io-triple',
    description: '车端按名称「业务名_IO号_电平(0/1)」（如 door1_1_1）控制数字输出；若与同名 Door 联动则先激光判门状态。',
    fields: []
  },

  FrozenIOArea: {
    group: 'FrozenIOArea',
    nameCodec: 'io-triple',
    description: '冻结/防卡门 IO 区：车端按名称「业务名_IO号_电平(0/1)」控制输出，车辆停滞时自动翻转电平重发开门信号。',
    fields: []
  },

  VIOArea: {
    group: 'VIOArea',
    nameCodec: 'io-triple',
    description: '虚拟 IO 区：进入区域后按名称「业务名_VIO位号_电平(0/1)」置位虚拟输入信号。',
    fields: []
  },

  Door: {
    group: 'Door',
    nameCodec: 'io-triple',
    description: '自动门检测区：车端统计落在区域内的激光点数判定门开/关；若需与 IOArea 联动，请保持「业务名_IO号_电平」完全一致。',
    fields: []
  },

  TurntableArea: {
    group: 'TurntableArea',
    nameCodec: 'turntable-angle',
    description: '转盘保持区：车端直接将区域名称解析为转盘保持角度整数（°），例如 90、-90、0。',
    fields: []
  },

  ForbiddenArea: {
    group: 'ForbiddenArea',
    description: '禁行区：路径规划与自动行驶禁止穿过该区域，无额外专属参数。',
    fields: []
  },

  ForbiddenLine: {
    group: 'ForbiddenLine',
    description: '禁行线：路径规划及原地旋转禁止跨越该线段，无额外专属参数。',
    fields: []
  },

  NoTaskArea: {
    group: 'NoTaskArea',
    description: '禁任务区：车辆位于此区域内时禁止下发或切换新任务，无额外专属参数。',
    fields: []
  },

  NoIOArea: {
    group: 'NoIOArea',
    description: '免 IO 区：进入区域后屏蔽常规 IO 检测，无额外专属参数。',
    fields: []
  },

  NoSonarArea: {
    group: 'NoSonarArea',
    description: '免超声区：进入区域后屏蔽超声波避障，无额外专属参数。',
    fields: []
  },

  NoReplanArea: {
    group: 'NoReplanArea',
    description: '禁重规划区：进入区域后临时关闭局部路径重规划，无额外专属参数。',
    fields: []
  },

  NoLostArea: {
    group: 'NoLostArea',
    description: '防丢定位区：进入区域后抑制定位丢失报警，无额外专属参数。',
    fields: []
  },

  NoLostSector: {
    group: 'NoLostSector',
    description: '防丢扇区：与防丢定位区等效，抑制该区域内定位丢失报警，无额外专属参数。',
    fields: []
  },

  NoRotateExitArea: {
    group: 'NoRotateExitArea',
    description: '禁旋转退出区：车辆退出该区域时禁止原地旋转，按直出路径驶离，无额外专属参数。',
    fields: []
  },

  LocateFixArea: {
    group: 'LocateFixArea',
    description: '定位修正区：供车端按区域名称触发局部定位策略，无额外 JSON 参数。',
    fields: []
  }
}

export const COMMON_FORKLIFT_IO_SHIELD_OPTIONS = [
  { value: 'io_21_disable', label: '屏蔽右避障 (IO21)' },
  { value: 'io_28_disable', label: '屏蔽左避障 (IO28)' }
] as const

export function getAreaSchema(group: string): AreaSchema | undefined {
  return AREA_SCHEMAS[group]
}

export function createDefaultAreaParams(group: string): Record<string, number | boolean | string> | undefined {
  const schema = AREA_SCHEMAS[group]
  if (!schema || !schema.fields.length) return undefined
  const out: Record<string, number | boolean | string> = {}
  for (const field of schema.fields) {
    out[field.key] = field.defaultValue
  }
  return out
}

export function extractAreaParamsFromSource(
  group: string,
  source: Record<string, unknown>
): Record<string, number | boolean | string> | undefined {
  const schema = AREA_SCHEMAS[group]
  if (!schema || !schema.fields.length) return undefined
  const out: Record<string, number | boolean | string> = {}
  for (const field of schema.fields) {
    const raw = source[field.key]
    if (field.kind === 'boolean') {
      out[field.key] = typeof raw === 'boolean' ? raw : raw === 'true' || raw === 1 ? true : Boolean(field.defaultValue)
    } else if (field.kind === 'int' || field.kind === 'number') {
      const n = Number(raw)
      out[field.key] = raw !== undefined && raw !== '' && Number.isFinite(n) ? (field.kind === 'int' ? Math.round(n) : n) : field.defaultValue
    } else {
      out[field.key] = typeof raw === 'string' ? raw : raw !== undefined && raw !== null ? String(raw) : String(field.defaultValue)
    }
  }
  return out
}

export function parseVelLimitFromName(name: string): number | undefined {
  const m = String(name || '').trim().match(/^V(\d+)$/i)
  if (!m) return undefined
  const n = Number(m[1])
  return Number.isFinite(n) && n > 0 ? n : undefined
}

export function parseAvoidHashName(name: string): { front: string; back: string; side: string } {
  let front = ''
  let back = ''
  let side = ''
  for (const part of String(name || '').split('#')) {
    const t = part.trim()
    if (!t) continue
    const head = t[0].toUpperCase()
    const val = t.slice(1)
    if (head === 'F' && /^-?\d+$/.test(val)) front = val
    else if (head === 'B' && /^-?\d+$/.test(val)) back = val
    else if (head === 'S' && /^-?\d+$/.test(val)) side = val
  }
  return { front, back, side }
}

export function formatAvoidHashName(parts: { front: string; back: string; side: string }): string {
  const items: string[] = []
  const f = parts.front.trim()
  const b = parts.back.trim()
  const s = parts.side.trim()
  if (f !== '' && Number.isFinite(Number(f))) items.push(`F${Math.round(Number(f))}`)
  if (b !== '' && Number.isFinite(Number(b))) items.push(`B${Math.round(Number(b))}`)
  if (s !== '' && Number.isFinite(Number(s))) items.push(`S${Math.round(Number(s))}`)
  return items.join('#')
}

export function parseIoTripleName(name: string): { label: string; channel: string; level: '0' | '1' } {
  const parts = String(name || '').trim().split('_')
  if (parts.length >= 3) {
    const levelRaw = parts[parts.length - 1]
    const channelRaw = parts[parts.length - 2]
    const labelRaw = parts.slice(0, parts.length - 2).join('_')
    if (/^\d+$/.test(channelRaw) && (levelRaw === '0' || levelRaw === '1')) {
      return { label: labelRaw, channel: channelRaw, level: levelRaw }
    }
  }
  return { label: String(name || '').trim(), channel: '', level: '1' }
}

export function formatIoTripleName(parts: { label: string; channel: string; level: '0' | '1' }): string {
  const label = parts.label.trim()
  const channel = parts.channel.trim()
  if (!label || !channel || !/^\d+$/.test(channel)) return label
  return `${label}_${Math.max(1, Math.min(32, Math.round(Number(channel))))}_${parts.level === '0' ? '0' : '1'}`
}
