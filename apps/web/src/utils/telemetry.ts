/**
 * 车载屏遥测与显示格式化工具：
 * 1. 定位分兼容真车千分制（0–1000，如 940 → 94%）与 mock 小数制（0–1，如 0.98 → 98%）
 * 2. 地图名剥离 .json / /project.json 后缀并识别 2D/3D 维度徽章
 */

export function normalizeLocScorePct(raw: unknown): number | null {
  if (raw == null || raw === '' || typeof raw === 'boolean') return null
  const n = Number(raw)
  if (!Number.isFinite(n) || n < 0) return null
  // 真车千分制为整数 0..1000（含 0/1/5 等极低分，严禁把整数 1 误判为 100%）；
  // Mock 小数制为非整数 (0, 1)（如 0.98 → 98%）
  const pct = !Number.isInteger(n) && n > 0 && n < 1 ? n * 100 : n / 10
  return Math.max(0, Math.min(100, Math.round(pct)))
}

export function isLocScoreLow(raw: unknown): boolean {
  if (raw == null || raw === '' || typeof raw === 'boolean') return false
  const n = Number(raw)
  if (!Number.isFinite(n) || n <= 0) return false
  const pct = normalizeLocScorePct(raw)
  return pct !== null && pct < 60
}

export function formatLocScoreText(raw: unknown, alarm?: string): string {
  if (alarm === 'lost') return '定位丢失'
  const pct = normalizeLocScorePct(raw)
  if (pct === null) return '定位 -'
  return `定位 ${pct}%`
}

export interface FormattedMapName {
  name: string
  dim: '2D' | '3D' | ''
}

/**
 * 从地图入口或路径中提取面向操作员的目录名/文件主名：
 * - "/usr/local/urobot/params/map/fmditu/project.json" -> "fmditu"
 * - "fmditu/project.json" -> "fmditu"
 * - "__3d_map_2d__fmditu.json" -> "fmditu"
 * - "zone-b.json" -> "zone-b"
 */
export function extractMapDirName(raw?: string): string {
  const s = String(raw || '').trim().replace(/\\/g, '/')
  if (!s) return ''
  if (/\/project\.json$/i.test(s)) {
    const dir = s.replace(/\/project\.json$/i, '').replace(/\/+$/, '')
    const parts = dir.split('/').filter(Boolean)
    return parts.length ? parts[parts.length - 1] : ''
  }
  const compatMatch = s.match(/(?:^|\/)__3d_map_2d__(.+)\.json$/i)
  if (compatMatch && compatMatch[1]) {
    return compatMatch[1]
  }
  const clean = s.replace(/\/+$/, '')
  const parts = clean.split('/').filter(Boolean)
  const leaf = parts.length ? parts[parts.length - 1] : clean
  if (/\.json$/i.test(leaf)) {
    return leaf.replace(/\.json$/i, '')
  }
  return leaf
}

/**
 * 3D 地图包入口显示目录名（fmditu/project.json -> fmditu），2D 保留原始文件名（zone-b.json）。
 */
export function formatMapLabelPreserve2dExt(raw?: string): string {
  const s = String(raw || '').trim()
  if (!s) return ''
  if (/\/project\.json$/i.test(s) || /(?:^|\/)__3d_map_2d__.+\.json$/i.test(s)) {
    return extractMapDirName(s) || s
  }
  return s
}

export function formatMapDisplay(rawName?: string, locMode?: string): FormattedMapName {
  const s = String(rawName || '').trim()
  if (!s) return { name: '-', dim: '' }

  const normMode = String(locMode || '').trim().toLowerCase()
  const isPackage = /\/project\.json$/i.test(s) || /(?:^|\/)__3d_map_2d__.+\.json$/i.test(s)
  const clean = extractMapDirName(s)

  let dim: '2D' | '3D' | '' = ''
  if (isPackage || normMode === '3d') dim = '3D'
  else if (normMode === '2d' || /\.json$/i.test(s)) dim = '2D'

  return { name: clean || s, dim }
}
