import { http } from '@/api/http'
import type { FpvCalibration, PalletTimeSync } from '@/utils/pallet'

export type HistoryStatus = 'succeeded' | 'failed' | 'cancelled'
export type HistorySource = 'hmi' | 'voice' | 'backend' | 'external'
export type HistoryCategory = 'pallet' | 'nav' | 'charge' | 'workflow' | 'external' | 'assist'
export type HistoryRange = 'day' | 'week' | 'month'

export interface HistoryStep {
  id: string
  type: string
  label: string
  call: string
  status: string
  startedTs: number | null
  endedTs: number | null
  durMs: number | null
  errorCode: string | null
}

export interface HistoryStepSummary {
  total: number
  succeeded: number
  failed: number
  skipped: number
}

export interface HistoryLoopInfo {
  isLoop: boolean
  completedRounds: number
  maxIterations: number
}

export interface HistoryFailure {
  code?: string
  title?: string
  category?: string
  severity?: string
  detail?: string
  suggestion?: string
  source?: string
  ts?: string
  nodeId?: string | null
  nodeLabel?: string
  occurredAt?: number
}

export interface HistoryTraceEntry {
  id?: number
  ts: number
  traceId?: string | null
  cat: string
  status: string
  msg: string
  durMs?: number | null
  data?: Record<string, unknown>
}

export interface HistoryPalletSnapshot {
  capturedAt: number
  sourceFile: string
  imageKind?: 'yolo_detect' | 'live_rgb' | string
  width: number
  height: number
  size: number
  url: string
  calibration?: FpvCalibration | null
}

export interface HistoryPalletStageItem {
  stage: string
  ts: number
  sampleCount?: number
  needFrames?: number
}

export interface HistoryPalletDiag {
  source?: string
  finalStage?: string
  lastActiveStage?: string
  stageHistory?: HistoryPalletStageItem[]
  filtered?: boolean
  sampleCount?: number
  needFrames?: number
  palletWidth?: number
  palletLength?: number
  rawLocal?: { x: number; y: number; th: number }
  alignment?: { longitudinalMm: number; lateralMm: number; headingDeg: number }
  timeSync?: PalletTimeSync
}

export interface HistoryRecord {
  runId: string
  flowId: string
  flowName: string
  source: HistorySource
  sourceLabel: string
  clientIp?: string | null
  stopClientIp?: string | null
  category: HistoryCategory
  categoryLabel: string
  startedTs: number
  endedTs: number
  durMs: number
  date: string
  status: HistoryStatus
  cancelReason: string | null
  cancelReasonText: string | null
  mapName: string | null
  batteryStart: number | null
  batteryEnd: number | null
  loop: HistoryLoopInfo | null
  steps: HistoryStep[]
  stepSummary: HistoryStepSummary
  failedNodeId: string | null
  failure?: HistoryFailure
  routeName: string | null
  routeId: string | null
  traceId: string | null
  traceCount: number
  traceSnapshot?: HistoryTraceEntry[]
  palletSnapshot?: HistoryPalletSnapshot
  palletDiag?: HistoryPalletDiag
}

export interface HistoryQueryParams {
  limit?: number
  offset?: number
  status?: string
  source?: string
  category?: string
  mapName?: string
  q?: string
  fromDate?: string
  toDate?: string
  hour?: number | null
  includeTrace?: boolean
}

export interface HistoryQueryResult {
  items: HistoryRecord[]
  total: number
  offset: number
  limit: number
  hasMore: boolean
  maps: string[]
}

export interface HistoryBucket {
  key: string
  label: string
  shortLabel: string
  date: string
  hour: number | null
  weekday?: number
  succeeded: number
  failed: number
  cancelled: number
  total: number
  successRate: number | null
}

export interface HistoryCategoryStat {
  key: HistoryCategory
  label: string
  total: number
  succeeded: number
  failed: number
  cancelled: number
  ratio: number
  successRate: number
}

export interface HistorySourceStat {
  key: HistorySource
  label: string
  total: number
  ratio: number
}

export interface HistoryFailureTop {
  code: string
  title: string
  category: string
  count: number
  ratio: number
}

export interface HistoryFlowTop {
  flowName: string
  category: HistoryCategory
  categoryLabel: string
  total: number
  succeeded: number
  failed: number
  cancelled: number
  successRate: number
  avgDurMs: number
}

export interface HistoryStatsResult {
  range: HistoryRange
  anchor: string
  period: {
    startDate: string
    endDate: string
    prevStartDate: string
    prevEndDate: string
    label: string
  }
  retainDays: number
  kpi: {
    total: number
    succeeded: number
    failed: number
    cancelled: number
    successRate: number
    totalDurMs: number
    avgDurMs: number
    loopRounds: number
    batteryUsedPct: number
    delta: {
      total: number
      totalPct: number
      successRate: number | null
      failed: number
      prevTotal: number
    }
  }
  buckets: HistoryBucket[]
  byCategory: HistoryCategoryStat[]
  bySource: HistorySourceStat[]
  topFailures: HistoryFailureTop[]
  topFlows: HistoryFlowTop[]
  maps: string[]
}

export const CATEGORY_COLORS: Record<string, string> = {
  pallet: '#3b82f6',
  nav: '#10b981',
  charge: '#f59e0b',
  workflow: '#8b5cf6',
  external: '#06b6d4',
  assist: '#64748b'
}

export const SOURCE_COLORS: Record<string, string> = {
  hmi: '#2563eb',
  voice: '#10b981',
  external: '#06b6d4',
  backend: '#8b5cf6'
}

export const CATEGORY_OPTIONS: Array<{ value: HistoryCategory; label: string }> = [
  { value: 'pallet', label: '搬运取放' },
  { value: 'nav', label: '点位导航' },
  { value: 'charge', label: '自动充电' },
  { value: 'workflow', label: '复合流程' },
  { value: 'external', label: '外部调度' },
  { value: 'assist', label: '辅助复位' }
]

export const SOURCE_OPTIONS: Array<{ value: HistorySource; label: string }> = [
  { value: 'hmi', label: '车载屏' },
  { value: 'voice', label: '语音' },
  { value: 'backend', label: '后台' },
  { value: 'external', label: '外部调度' }
]

export function formatDurationMs(ms?: number | null): string {
  if (ms == null || ms < 0) return '-'
  const sec = Math.max(0, Math.round(ms / 1000))
  if (sec >= 3600) {
    const h = Math.floor(sec / 3600)
    const m = Math.floor((sec % 3600) / 60)
    return `${h} 时 ${m} 分`
  }
  if (sec >= 60) {
    const m = Math.floor(sec / 60)
    const s = sec % 60
    return s > 0 ? `${m} 分 ${s} 秒` : `${m} 分`
  }
  if (ms > 0 && ms < 1000) return `${(ms / 1000).toFixed(1)} 秒`
  return `${sec} 秒`
}

export function formatShortDur(ms?: number | null): string {
  if (ms == null || ms < 0) return '-'
  if (ms < 1000) return `${Math.round(ms)}ms`
  const sec = ms / 1000
  if (sec < 60) return `${sec >= 10 ? Math.round(sec) : sec.toFixed(1)}s`
  const m = Math.floor(sec / 60)
  const s = Math.round(sec % 60)
  return `${m}m${s}s`
}

export function todayIso(): string {
  const d = new Date()
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

export function shiftAnchor(range: HistoryRange, anchor: string, delta: number): string {
  const parts = anchor.split('-').map(Number)
  const d = new Date(parts[0], (parts[1] || 1) - 1, parts[2] || 1)
  if (range === 'day') {
    d.setDate(d.getDate() + delta)
  } else if (range === 'week') {
    d.setDate(d.getDate() + delta * 7)
  } else {
    d.setDate(1)
    d.setMonth(d.getMonth() + delta)
  }
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

export async function queryHistory(params: HistoryQueryParams = {}): Promise<HistoryQueryResult> {
  const clean: Record<string, unknown> = {}
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') clean[k] = v
  }
  const { data } = await http.get('/history', { params: clean })
  return data
}

export async function getHistoryDetail(runId: string): Promise<HistoryRecord> {
  const { data } = await http.get(`/history/${encodeURIComponent(runId)}`)
  return data
}

export async function getHistoryStats(params: {
  range?: HistoryRange
  anchor?: string
  source?: string
  category?: string
  mapName?: string
} = {}): Promise<HistoryStatsResult> {
  const clean: Record<string, unknown> = {}
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') clean[k] = v
  }
  const { data } = await http.get('/history/stats', { params: clean })
  return data
}

export async function exportHistoryFile(
  format: 'json' | 'csv',
  params: HistoryQueryParams = {}
): Promise<Blob> {
  const clean: Record<string, unknown> = { format }
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') clean[k] = v
  }
  const { data } = await http.get('/history/export', {
    params: clean,
    responseType: 'blob'
  })
  return data as Blob
}

export async function deleteHistoryRun(runId: string): Promise<{ succeed: boolean; runId: string }> {
  const { data } = await http.delete(`/history/${encodeURIComponent(runId)}`)
  return data
}

export async function cleanupHistory(payload: {
  mode: 'day' | 'before_date' | 'all'
  date?: string
  confirm?: boolean
}): Promise<{ succeed: boolean; deletedRecords: number; deletedDays: number }> {
  const { data } = await http.post('/history/cleanup', payload)
  return data
}

export async function fetchHistoryPalletSnapshotBlob(runId: string): Promise<Blob> {
  const { data } = await http.get(`/history/${encodeURIComponent(runId)}/pallet-snapshot`, {
    responseType: 'blob'
  })
  return data as Blob
}
