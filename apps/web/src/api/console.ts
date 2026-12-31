import { http, getPairToken } from '@/api/http'
import { config } from '@/config'

export type GyroLimits = {
  heartbeatMs: number
  watchdogMs: number
  maxTrans: number
  maxRot: number
  requireAvoid: boolean
  allowSpinInPlace: boolean
}

export type ConsoleStatus = {
  estopLatched: boolean
  avoidEnabled: boolean
  forkBusy: boolean
  chassisMoving: boolean
  allowRemoteForce: boolean
  directDriver?: Record<string, any>
  limits: {
    trans: { min: number; max: number; step: number; default: number; unsafeMax: number }
    rot: number
    gyro?: GyroLimits
    forkLift: { min: number; max: number; step: number; confirmThreshold: number }
    forkExtend: { min: number; max: number; step: number; tolerance: number; confirmThreshold?: number }
  }
}

export type SelfCheck = {
  ok: boolean
  core: { ok: boolean; detail?: string }
  jarvis: { ok: boolean; latencyMs?: number; error?: string }
  rosbridge: { ok: boolean; status?: string; detail?: string }
  directDriver?: Record<string, any>
}

const ERROR_TEXT: Record<string, string> = {
  no_site: '没有控制权',
  not_local: '只有车载屏可以执行',
  estop: '急停中',
  fork_busy: '货叉动作未完成',
  chassis_moving: '车体还在动',
  robot_moving: '车辆未停稳',
  flow_running: '任务流执行中',
  calibration_running: '自动标定运行中，禁止控车',
  auto_localize_busy: '自动定位校准进行中，禁止控车',
  avoid_disabled: '实车体感控制要求避障处于开启状态，请先开启避障',
  manual_mode: '当前处于手动模式，请切回自动模式后再下发指令',
  confirm_required: '需要确认',
  not_supported: '当前车辆不支持',
  invalid_direction: '方向无效',
  invalid_params: '参数无效',
  invalid_kiosk: '车载屏口令无效',
  invalid_ticket: '二维码已失效',
  use_console: '请走控制台接口',
  params_root_unavailable: '车端参数目录不可用',
  invalid_path: '文件路径无效',
  blocked_path: '该目录受保护，禁止在此修改',
  blocked_file_type: '该文件类型不支持编辑',
  file_not_found: '配置文件不存在',
  file_conflict: '文件已被其他终端修改，请刷新后重试',
  invalid_json: 'JSON 语法格式错误',
  json_root_type_mismatch: 'JSON 根节点类型不能变更',
  advanced_unlock_required: '非白名单文件需先开启高级编辑解锁',
  restart_unavailable: '当前环境不支持直接重启 urobot.service',
  restart_timeout: '重启服务超时',
  restart_failed: '重启服务失败'
}

export function consoleErrorMessage(e: any): string {
  const data = e?.response?.data
  const code = data?.error
  if (typeof data?.message === 'string' && data.message.trim()) return data.message.trim()
  return ERROR_TEXT[code] || code || e?.message || '操作失败'
}

export async function getSelfCheck(): Promise<SelfCheck> {
  const { data } = await http.get('/console/selfcheck')
  return data
}

export async function pairLocal(kioskToken: string) {
  const { data } = await http.post('/pair/local', { kioskToken })
  return data as {
    succeed: boolean
    pairToken: string
    clientId: string
    expiresAt: number
    vehicleId: string
    local: boolean
  }
}

export async function joinByTicket(ticket: string) {
  const { data } = await http.post('/pair/join', { ticket })
  return data as {
    succeed: boolean
    pairToken: string
    clientId: string
    expiresAt: number
    vehicleId: string
    local: boolean
    siteSessionId?: string
    siteExpiresAt?: number
    holderClientId?: string
  }
}

export type TlsStatus = {
  enabled: boolean
  active: boolean
  port: number
  hasCaCert: boolean
  httpsUrl: string
  caUrl: string
}

export async function getTlsStatus(): Promise<TlsStatus> {
  const { data } = await http.get('/tls/status')
  return data as TlsStatus
}

export async function getJoinTicket() {
  const { data } = await http.get('/pair/join-ticket')
  return data as { ticket: string; expiresAt: number; url: string; httpsUrl?: string; tls?: TlsStatus }
}

export async function createPairHandoff() {
  const { data } = await http.post('/pair/handoff')
  return data as { succeed: boolean; ticket: string; expiresAt: number }
}

export async function getSetup() {
  const { data } = await http.get('/console/setup')
  return data as { completed: boolean; completedAt?: number }
}

export async function completeSetup() {
  const { data } = await http.post('/console/setup/complete')
  return data
}

export async function resetSetup() {
  const { data } = await http.post('/console/setup/reset')
  return data
}

export async function getConsoleStatus(): Promise<ConsoleStatus> {
  const { data } = await http.get('/console/status')
  return data
}

export async function consoleDrive(body: { direction: string; trans: number; start?: boolean }) {
  const { data } = await http.post('/console/drive', body)
  return data
}

export async function consoleDriveVector(
  body: {
    trans: number
    rot: number
    start?: boolean
    sessionId: string
    seq: number
  },
  signal?: AbortSignal
) {
  const { data } = await http.post('/console/drive/vector', body, { timeout: 3000, signal })
  return data as {
    succeed: boolean
    trans: number
    rot: number
    stopped?: boolean
    ignored?: string
    watchdogMs?: number
  }
}

export async function consoleDriveStop(sessionId?: string) {
  const { data } = await http.post('/console/drive/stop', sessionId ? { sessionId } : {})
  return data
}

/** 页面关闭/隐藏时兜底发停机请求（keepalive，避免浏览器取消 axios 请求）。 */
export function consoleDriveStopKeepalive(sessionId?: string) {
  if (typeof fetch !== 'function') return
  const token = getPairToken()
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  const url = `${config.apiBase.replace(/\/$/, '')}/console/drive/stop`
  try {
    void fetch(url, {
      method: 'POST',
      headers,
      body: JSON.stringify(sessionId ? { sessionId } : {}),
      keepalive: true
    }).catch(() => {})
  } catch {
    /* 忽略卸载期网络异常 */
  }
}

export async function consoleAvoid(enabled: boolean, confirm = false) {
  const { data } = await http.post('/console/avoid', { enabled, confirm })
  return data
}

export async function consoleFork(body: {
  axis: 'lift' | 'extend'
  mode: 'step' | 'target'
  delta?: number
  pos?: number
  confirm?: boolean
}) {
  const { data } = await http.post('/console/fork', body)
  return data
}

export async function consoleStop() {
  const { data } = await http.post('/console/stop')
  return data
}

export async function consoleEstop() {
  const { data } = await http.post('/console/estop')
  return data
}

export async function consoleEstopRelease(confirm: boolean) {
  const { data } = await http.post('/console/estop/release', { confirm })
  return data
}

export type ParamItem = {
  name?: string
  name_zh?: string
  desc?: string
  desc_zh?: string
  unit?: string
  effect?: 'immediate' | 'restart_urobot' | string
  type?: string
  ranges?: number[]
  default?: any
  editable?: boolean
}

export type ParamSection = {
  editable: boolean
  items: Record<string, ParamItem>
}

export type ParamSectionMeta = {
  title: string
  group: string
  effect: 'immediate' | 'restart_urobot' | string
  desc?: string
}

export type QuickField = {
  id: string
  source: 'runtime' | 'file'
  section?: string
  file?: string
  path?: string
  key: string
  name_zh: string
  desc_zh?: string
  unit?: string
  type: 'int' | 'double' | 'bool' | 'string' | string
  ranges?: number[]
  default: any
  editable: boolean
  effect: 'immediate' | 'restart_urobot' | string
}

export type QuickGroup = {
  id: string
  title: string
  source: 'runtime' | 'file'
  section?: string
  file?: string
  sha256?: string
  effect: 'immediate' | 'restart_urobot' | string
  available: boolean
  fields: QuickField[]
}

export type QuickCard = {
  id: string
  title: string
  subtitle: string
  icon?: string
  previewFocus?: { section: string; key: string } | null
  summaries: { label: string; value: any; unit?: string }[]
  groups: QuickGroup[]
}

export type RosLaserPreview = {
  enable: boolean
  x_m: number
  y_m: number
  yaw_deg: number
  angle_min: number
  angle_max: number
  range_min: number
  range_max: number
  flipped: boolean
}

export type PendingRestartState = {
  pending: boolean
  targets: string[]
  updatedAt: number
}

export type ConsoleParamsResponse = {
  succeed: boolean
  sections: Record<string, ParamSection>
  sectionMeta?: Record<string, ParamSectionMeta>
  quickCards?: QuickCard[]
  rosLasers?: Record<string, RosLaserPreview>
  robotSubType?: string
  paramsRoot?: string
  paramsRootAvailable?: boolean
  pendingRestart?: PendingRestartState
  restartService?: string
}

export async function getConsoleParams() {
  const { data } = await http.get('/console/params')
  return data as ConsoleParamsResponse
}

export async function applyConsoleParams(changes: Record<string, Record<string, any>>, confirm: boolean) {
  const { data } = await http.post('/console/params', { changes, confirm })
  return data as {
    succeed: boolean
    backupId?: string
    restartRequired?: boolean
    pendingRestart?: PendingRestartState
  }
}

export type ParamBackupItem = {
  id: string
  ts: number
  clientId: string
  kind?: 'runtime' | 'file' | string
  target?: string
  summary?: string
}

export async function getParamBackups() {
  const { data } = await http.get('/console/params/backups')
  return data as { backups: ParamBackupItem[] }
}

export async function restoreParamBackup(backupId: string, confirm: boolean) {
  const { data } = await http.post('/console/params/restore', { backupId, confirm })
  return data as {
    succeed: boolean
    kind?: string
    target?: string
    backupId?: string
    restartRequired?: boolean
    pendingRestart?: PendingRestartState
  }
}

export async function getParamLog() {
  const { data } = await http.get('/console/params/log')
  return data as { log: Record<string, any>[] }
}

export type ParamFileNode = {
  type: 'dir' | 'file'
  name: string
  path: string
  label?: string
  desc?: string
  whitelist?: boolean
  highRisk?: boolean
  restartScope?: string
  activeRef?: boolean
  referencedBy?: string[]
  legacy?: boolean
  isJson?: boolean
  size?: number
  mtime?: number
  children?: ParamFileNode[]
}

export type ParamFileTreeResponse = {
  succeed: boolean
  available: boolean
  root: string
  rosTree: ParamFileNode[]
  businessTree: ParamFileNode[]
  counts: { ros: number; business: number; whitelist: number }
}

export type ParamFileDetail = {
  path: string
  name: string
  label: string
  desc: string
  content: string
  parsed: any
  isJson: boolean
  jsonError?: string
  sha256: string
  size: number
  mtime: number
  whitelist: boolean
  writable: boolean
  advancedWritable: boolean
  highRisk: boolean
  restartScope: string
  activeRef: boolean
  referencedBy: string[]
}

export async function getParamFileTree() {
  const { data } = await http.get('/console/params/files/tree')
  return data as ParamFileTreeResponse
}

export type ParamFileSearchHit = {
  path: string
  fileName: string
  fileLabel: string
  scope: 'ros' | 'business'
  keyPath: string
  leafKey: string
  valuePreview: string
  line: number
  matchIn: 'key' | 'value' | 'text'
  whitelist: boolean
  highRisk: boolean
  activeRef: boolean
  legacy: boolean
}

export type ParamFileSearchResponse = {
  succeed: boolean
  available: boolean
  query: string
  items: ParamFileSearchHit[]
  total: number
  truncated: boolean
}

export async function searchParamFiles(q: string, limit = 80) {
  const { data } = await http.get('/console/params/files/search', { params: { q, limit } })
  return data as ParamFileSearchResponse
}

export async function getParamFileContent(path: string) {
  const { data } = await http.get('/console/params/files/content', { params: { path } })
  return data as { succeed: boolean; file: ParamFileDetail }
}

export async function patchParamFile(body: {
  path: string
  patches: Record<string, any>
  confirm: boolean
  expectedSha256?: string
  unlockAdvanced?: boolean
}) {
  const { data } = await http.post('/console/params/files/patch', body)
  return data as {
    succeed: boolean
    path: string
    sha256: string
    backupId: string
    restartRequired: boolean
    pendingRestart?: PendingRestartState
  }
}

export async function saveParamFile(body: {
  path: string
  content: string
  confirm: boolean
  expectedSha256?: string
  unlockAdvanced?: boolean
}) {
  const { data } = await http.post('/console/params/files/save', body)
  return data as {
    succeed: boolean
    path: string
    sha256: string
    content: string
    backupId: string
    restartRequired: boolean
    pendingRestart?: PendingRestartState
  }
}

export async function restartUrobotService(confirm: boolean) {
  const { data } = await http.post('/console/params/restart-service', { confirm })
  return data as {
    succeed: boolean
    service: string
    restartedAt: number
    estimatedRecoverySec: number
    pendingRestart?: PendingRestartState
    message?: string
  }
}

export type PalletCameraCalibration = {
  source: string
  fx: number
  fy: number
  cx: number
  cy: number
  posX: number
  posY: number
  posZ: number
  rotX: number
  rotY: number
  rotZ: number
  calibWidth: number
  calibHeight: number
  forkSpacingMm: number
  forkYmm: number
}

export type PalletCameraStatus = {
  succeed?: boolean
  enabled: boolean
  backend: 'ros' | 'mock' | string
  available: boolean
  streaming: boolean
  mode: 'rgb' | 'depth' | 'detect'
  topic: string
  enableService: string
  subscribers: number
  hasFrame: boolean
  lastFrameTs: number
  width: number
  height: number
  fps: number
  previewEnabled: boolean
  palletTaskActive: boolean
  calibration?: PalletCameraCalibration | null
  error: string
}

export async function getPalletCameraStatus(): Promise<PalletCameraStatus> {
  const { data } = await http.get('/console/pallet-camera/status')
  return data as PalletCameraStatus
}

export async function setPalletCameraEnable(enable: boolean) {
  const { data } = await http.post('/console/pallet-camera/enable', { enable })
  return data as { succeed: boolean; enable: boolean; message?: string; status?: PalletCameraStatus }
}
