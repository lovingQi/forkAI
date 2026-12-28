import type { PointCraftProfile } from '@/hmi/api/hmi'

export type PointCraftKind = 'none' | 'pick' | 'place' | 'both'

export interface PointCraftInfo {
  kind: PointCraftKind
  hasPick: boolean
  hasPlace: boolean
  isSlot: boolean
  shortTag: string
  fullLabel: string
  firstAlias: string
  aliases: string[]
  pickMode?: 'blind' | 'vision'
  pickApproach?: string | null
  placeApproach?: string | null
}

export interface SlotPalette {
  bayFill: string
  bayStroke: string
  badgeFill: string
  badgeStroke: string
  iconColor: string
  yawColor: string
  pillBg: string
  pillBorder: string
  pillText: string
  chipBg: string
  chipText: string
}

const EMPTY_CRAFT: PointCraftInfo = {
  kind: 'none',
  hasPick: false,
  hasPlace: false,
  isSlot: false,
  shortTag: '',
  fullLabel: '',
  firstAlias: '',
  aliases: []
}

export function findPointProfile(
  profiles: Record<string, PointCraftProfile> | null | undefined,
  name: string
): PointCraftProfile | undefined {
  if (!profiles || !name) return undefined
  const clean = name.trim()
  if (!clean) return undefined
  if (Object.prototype.hasOwnProperty.call(profiles, clean)) return profiles[clean]
  const low = clean.toLowerCase()
  for (const key of Object.keys(profiles)) {
    if (key.toLowerCase() === low) return profiles[key]
  }
  return undefined
}

export function describePointCraft(profile?: PointCraftProfile | null): PointCraftInfo {
  if (!profile) return EMPTY_CRAFT
  const hasPick = Boolean(profile.pick?.enabled)
  const hasPlace = Boolean(profile.place?.enabled)
  const aliases = Array.isArray(profile.aliases)
    ? profile.aliases.map((a) => String(a || '').trim()).filter(Boolean)
    : []
  const firstAlias = aliases[0] || ''
  if (!hasPick && !hasPlace) {
    if (!aliases.length) return EMPTY_CRAFT
    return {
      kind: 'none',
      hasPick: false,
      hasPlace: false,
      isSlot: false,
      shortTag: '',
      fullLabel: '',
      firstAlias,
      aliases
    }
  }
  const kind: PointCraftKind = hasPick && hasPlace ? 'both' : hasPick ? 'pick' : 'place'
  const shortTag = kind === 'both' ? '取/放' : kind === 'pick' ? '取' : '放'
  const fullLabel = kind === 'both' ? '取/放库位' : kind === 'pick' ? '取货库位' : '放货库位'
  return {
    kind,
    hasPick,
    hasPlace,
    isSlot: true,
    shortTag,
    fullLabel,
    firstAlias,
    aliases,
    pickMode: hasPick ? profile.pick?.mode : undefined,
    pickApproach: hasPick ? profile.pick?.approach_point || null : null,
    placeApproach: hasPlace ? profile.place?.approach_point || null : null
  }
}

export function getSlotPalette(kind: PointCraftKind, light = false): SlotPalette {
  const chipBg =
    kind === 'place' ? (light ? '#0284c7' : '#0ea5e9') : kind === 'both' ? '#c2410c' : '#ea580c'
  if (light) {
    return {
      bayFill: 'rgba(234, 88, 12, 0.14)',
      bayStroke: '#ea580c',
      badgeFill: '#ea580c',
      badgeStroke: '#ffffff',
      iconColor: '#ffffff',
      yawColor: '#c2410c',
      pillBg: 'rgba(255, 247, 237, 0.96)',
      pillBorder: '#ea580c',
      pillText: '#7c2d12',
      chipBg,
      chipText: '#ffffff'
    }
  }
  return {
    bayFill: 'rgba(249, 115, 22, 0.22)',
    bayStroke: '#fb923c',
    badgeFill: '#ea580c',
    badgeStroke: '#ffedd5',
    iconColor: '#ffffff',
    yawColor: '#fdba74',
    pillBg: 'rgba(34, 17, 6, 0.94)',
    pillBorder: '#fb923c',
    pillText: '#fff7ed',
    chipBg,
    chipText: '#ffffff'
  }
}

/**
 * 绘制高辨识度「库位点」地面框 + 托盘货箱图标 + 朝向箭头。
 * 用于 MapEditor 与 CanvasView 统一视觉语言，一眼区分普通路径点与取/放货库位点。
 */
export function drawCanvasSlotMarker(
  ctx: CanvasRenderingContext2D,
  sx: number,
  sy: number,
  yawDeg: number,
  craft: PointCraftInfo,
  opts: {
    light?: boolean
    isSelected?: boolean
    isLinkOrigin?: boolean
    compact?: boolean
    showYaw?: boolean
  } = {}
) {
  const light = Boolean(opts.light)
  const isSelected = Boolean(opts.isSelected)
  const isLinkOrigin = Boolean(opts.isLinkOrigin)
  const compact = Boolean(opts.compact)
  const showYaw = opts.showYaw !== false
  const pal = getSlotPalette(craft.kind, light)

  const bayHalf = compact ? 12 : 13.5
  const badgeHalf = compact ? 8 : 9
  const bracketLen = compact ? 5.2 : 6.2
  const s = badgeHalf / 9

  ctx.save()

  // 1. 选中 / 连线起点高亮外框
  if (isSelected || isLinkOrigin) {
    const selHalf = bayHalf + 4.5
    ctx.fillStyle = isLinkOrigin ? 'rgba(56, 189, 248, 0.28)' : 'rgba(250, 204, 21, 0.28)'
    ctx.strokeStyle = isLinkOrigin ? '#38bdf8' : '#facc15'
    ctx.lineWidth = 2.6
    ctx.beginPath()
    ctx.roundRect(sx - selHalf, sy - selHalf, selHalf * 2, selHalf * 2, 7)
    ctx.fill()
    ctx.stroke()
  }

  // 2. 地面库位框底色
  ctx.fillStyle = pal.bayFill
  ctx.beginPath()
  ctx.roundRect(sx - bayHalf, sy - bayHalf, bayHalf * 2, bayHalf * 2, 4.5)
  ctx.fill()

  // 3. 四角 L 型库位地标线（仓储地面库位框视觉特征）
  ctx.strokeStyle = isSelected ? '#facc15' : pal.bayStroke
  ctx.lineWidth = compact ? 1.8 : 2.1
  ctx.lineCap = 'round'
  ctx.beginPath()
  // 左上
  ctx.moveTo(sx - bayHalf, sy - bayHalf + bracketLen)
  ctx.lineTo(sx - bayHalf, sy - bayHalf)
  ctx.lineTo(sx - bayHalf + bracketLen, sy - bayHalf)
  // 右上
  ctx.moveTo(sx + bayHalf - bracketLen, sy - bayHalf)
  ctx.lineTo(sx + bayHalf, sy - bayHalf)
  ctx.lineTo(sx + bayHalf, sy - bayHalf + bracketLen)
  // 右下
  ctx.moveTo(sx + bayHalf, sy + bayHalf - bracketLen)
  ctx.lineTo(sx + bayHalf, sy + bayHalf)
  ctx.lineTo(sx + bayHalf - bracketLen, sy + bayHalf)
  // 左下
  ctx.moveTo(sx - bayHalf + bracketLen, sy + bayHalf)
  ctx.lineTo(sx - bayHalf, sy + bayHalf)
  ctx.lineTo(sx - bayHalf, sy + bayHalf - bracketLen)
  ctx.stroke()

  // 4. 朝向指示箭头（从库位框外沿指向进叉/车头方向）
  if (showYaw) {
    const rad = (yawDeg * Math.PI) / 180
    const dx = Math.cos(rad)
    const dy = -Math.sin(rad)
    const startR = badgeHalf + 1
    const shaftEndR = bayHalf + (compact ? 6.5 : 7.5)
    const tipR = shaftEndR + 4
    const ax = sx + dx * startR
    const ay = sy + dy * startR
    const bx = sx + dx * shaftEndR
    const by = sy + dy * shaftEndR
    const tx = sx + dx * tipR
    const ty = sy + dy * tipR
    const px = -dy
    const py = dx

    ctx.strokeStyle = isSelected ? '#facc15' : pal.yawColor
    ctx.lineWidth = 2.1
    ctx.lineCap = 'round'
    ctx.beginPath()
    ctx.moveTo(ax, ay)
    ctx.lineTo(bx, by)
    ctx.stroke()

    ctx.fillStyle = isSelected ? '#facc15' : pal.yawColor
    ctx.beginPath()
    ctx.moveTo(tx, ty)
    ctx.lineTo(bx + px * 3.4, by + py * 3.4)
    ctx.lineTo(bx - px * 3.4, by - py * 3.4)
    ctx.closePath()
    ctx.fill()
  }

  // 5. 中心高对比度库位橙色圆角方块徽章
  ctx.fillStyle = pal.badgeFill
  ctx.strokeStyle = isSelected ? '#fef08a' : pal.badgeStroke
  ctx.lineWidth = 1.6
  ctx.beginPath()
  ctx.roundRect(sx - badgeHalf, sy - badgeHalf, badgeHalf * 2, badgeHalf * 2, 4)
  ctx.fill()
  ctx.stroke()

  // 6. 白色托盘 + 货箱图标（清晰传达「货位/库位」）
  ctx.fillStyle = pal.iconColor
  // 货箱主体
  ctx.beginPath()
  ctx.roundRect(sx - 4.7 * s, sy - 5.2 * s, 9.4 * s, 5.1 * s, 1.1 * s)
  ctx.fill()
  // 货箱顶封胶带缺口
  ctx.fillStyle = pal.badgeFill
  ctx.fillRect(sx - 0.85 * s, sy - 5.2 * s, 1.7 * s, 2.1 * s)
  // 托盘横板与三支脚
  ctx.fillStyle = pal.iconColor
  ctx.fillRect(sx - 5.6 * s, sy + 1.0 * s, 11.2 * s, 1.7 * s)
  ctx.fillRect(sx - 5.2 * s, sy + 2.7 * s, 2.0 * s, 2.1 * s)
  ctx.fillRect(sx - 1.0 * s, sy + 2.7 * s, 2.0 * s, 2.1 * s)
  ctx.fillRect(sx + 3.2 * s, sy + 2.7 * s, 2.0 * s, 2.1 * s)

  ctx.restore()
}

/**
 * 绘制库位点双段式高对比度标签胶囊：[取 / 放 / 取/放] 彩色角标 + 点位名（可选别名）。
 */
export function drawCanvasSlotLabel(
  ctx: CanvasRenderingContext2D,
  sx: number,
  sy: number,
  name: string,
  craft: PointCraftInfo,
  opts: {
    light?: boolean
    isSelected?: boolean
    labelBelow?: boolean
    alias?: string
    compact?: boolean
  } = {}
) {
  const light = Boolean(opts.light)
  const isSelected = Boolean(opts.isSelected)
  const labelBelow = Boolean(opts.labelBelow)
  const compact = Boolean(opts.compact)
  const pal = getSlotPalette(craft.kind, light)
  const nameText = opts.alias ? `${name} · ${opts.alias}` : name

  ctx.save()

  const chipFont = compact ? '700 10px sans-serif' : '700 10.5px sans-serif'
  const nameFont = isSelected
    ? '700 12px sans-serif'
    : compact
      ? '700 11px sans-serif'
      : '700 11.5px sans-serif'

  ctx.font = chipFont
  const chipTextW = ctx.measureText(craft.shortTag).width
  const chipPadX = 4.5
  const chipW = chipTextW + chipPadX * 2

  ctx.font = nameFont
  const nameW = ctx.measureText(nameText).width

  const padLeft = 3
  const gap = 5
  const padRight = 6
  const boxH = compact ? 19 : 20
  const boxW = padLeft + chipW + gap + nameW + padRight
  const bx = sx - boxW / 2
  const by = labelBelow ? sy + (compact ? 16 : 18) : sy - (boxH + (compact ? 16 : 18))

  // 外胶囊底色与边框
  ctx.fillStyle = isSelected ? 'rgba(245, 158, 11, 0.96)' : pal.pillBg
  ctx.strokeStyle = isSelected ? '#fef08a' : pal.pillBorder
  ctx.lineWidth = isSelected ? 1.5 : 1.15
  ctx.beginPath()
  ctx.roundRect(bx, by, boxW, boxH, 5.5)
  ctx.fill()
  ctx.stroke()

  // 左侧工艺类型色块（取 / 放 / 取/放）
  const chipX = bx + padLeft
  const chipY = by + 2.5
  const chipH = boxH - 5
  ctx.fillStyle = isSelected ? '#78350f' : pal.chipBg
  ctx.beginPath()
  ctx.roundRect(chipX, chipY, chipW, chipH, 3.5)
  ctx.fill()

  ctx.font = chipFont
  ctx.fillStyle = pal.chipText
  ctx.textBaseline = 'middle'
  ctx.fillText(craft.shortTag, chipX + chipPadX, chipY + chipH / 2 + 0.5)

  // 右侧点位名称（+ 别名）
  ctx.font = nameFont
  ctx.fillStyle = isSelected ? '#0f172a' : pal.pillText
  ctx.fillText(nameText, chipX + chipW + gap, by + boxH / 2 + 0.5)

  ctx.restore()
}
