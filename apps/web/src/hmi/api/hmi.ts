/** 车载屏接口。写操作自动带解锁凭证。 */
import { http } from '@/api/http'
import { useHmiStore } from '@/hmi/stores/hmi'
import type { FaultCatalogEntry } from '@/utils/faults'

function unlockHeader(): Record<string, string> {
  try {
    const token = useHmiStore().unlockToken
    return token ? { 'X-Hmi-Unlock': token } : {}
  } catch {
    return {}
  }
}

export type WakeSensitivity = 'low' | 'medium' | 'high'

export interface HmiSettings {
  theme: 'light' | 'dark'
  volume: number
  idleSeconds: number
  standbyPoint: string | null
  hasPassword: boolean
  wakeEnabled: boolean
  wakeWord: string
  wakeSensitivity: WakeSensitivity
  wakeContinuousSeconds: number
}

export interface WakeStatus {
  available: boolean
  error?: string
  enabled: boolean
  wakeWord: string
  sensitivity: WakeSensitivity
  continuousSeconds: number
  modelDir?: string
}

export async function getWakeStatus(): Promise<WakeStatus> {
  const { data } = await http.get('/voice/wake-status')
  return data
}

export async function getHmiSettings(): Promise<HmiSettings> {
  const { data } = await http.get('/hmi/settings')
  return data
}

export async function putHmiSettings(patch: Partial<HmiSettings>) {
  const { data } = await http.put('/hmi/settings', patch, { headers: unlockHeader() })
  return data
}

export async function verifyHmiPassword(password: string) {
  const { data } = await http.post('/hmi/password/verify', { password })
  return data as { succeed: boolean; token: string; expiresAt: number }
}

export async function setHmiPassword(oldPassword: string, next: string) {
  const { data } = await http.post('/hmi/password', { old: oldPassword, new: next })
  return data
}

export interface UtteranceItem {
  key: string
  default: string
  text: string
  overridden: boolean
  scene: string
}

export async function getHmiUtterances(): Promise<UtteranceItem[]> {
  const { data } = await http.get('/hmi/utterances')
  return data.items
}

export async function putHmiUtterance(key: string, text: string | null) {
  const { data } = await http.put('/hmi/utterances', { key, text }, { headers: unlockHeader() })
  return data
}

export async function resetHmiUtterances() {
  const { data } = await http.post('/hmi/utterances/reset-all', {}, { headers: unlockHeader() })
  return data
}

export async function getHmiInfo() {
  const { data } = await http.get('/hmi/info')
  return data
}

export async function getHmiHistory(limit = 50) {
  const { data } = await http.get('/hmi/history', { params: { limit } })
  return data.items as Array<Record<string, any>>
}

export async function getHmiFaultCatalog(): Promise<Record<string, FaultCatalogEntry>> {
  const { data } = await http.get('/hmi/fault-catalog')
  return (data?.catalog && typeof data.catalog === 'object' ? data.catalog : {}) as Record<string, FaultCatalogEntry>
}

export interface WifiHotspot {
  ssid: string
  signal: number
  bars: number
  security: 'open' | 'wpa'
  inUse: boolean
}

export interface NetworkStatus {
  scanAvailable: boolean
  netplanAvailable: boolean
  jarvisParamsConfigured: boolean
  busy: boolean
  preferred: 'wifi' | '5g' | null
  actual: 'wifi' | '5g' | 'unknown'
  restartRequired: boolean
  wifi: {
    interface: string | null
    mac?: string
    interfaces: Array<{ device: string; mac?: string }>
    needPick: boolean
    ssid: string
    connectedSsid?: string
    hasPassword: boolean
    method: 'manual' | 'auto' | null
    ip: string
    netmask: string
    gateway: string
    dns: string
    liveIp: string
    liveNetmask: string
    liveGateway: string
    liveDns: string
    liveDynamic: boolean
    unfinished: boolean
  }
  fiveg: {
    interface: string
    mac?: string
    interfaces: Array<{ device: string; address: string; mac?: string }>
    address: string
    robotIp: string
  }
}

export async function getNetwork(): Promise<NetworkStatus> {
  const { data } = await http.get('/hmi/network')
  return data
}

export async function scanWifi(): Promise<WifiHotspot[]> {
  const { data } = await http.post('/hmi/network/wifi/scan')
  return data.hotspots
}

export async function setWifiInterface(iface: string) {
  const { data } = await http.put('/hmi/network/wifi-interface', { interface: iface }, { headers: unlockHeader() })
  return data
}

export async function connectWifi(body: { ssid: string; password: string; security: string }) {
  const { data } = await http.post('/hmi/network/wifi/connect', body, { headers: unlockHeader() })
  return data as { ip: string; netmask: string; gateway: string; dns: string }
}

export async function cancelWifi() {
  const { data } = await http.post('/hmi/network/wifi/cancel', {}, { headers: unlockHeader() })
  return data
}

export async function saveWifi(body: {
  ssid: string
  password: string
  security: string
  method: 'auto' | 'manual'
  ip?: string
  netmask?: string
  gateway?: string
  dns?: string
}) {
  const { data } = await http.put('/hmi/network/wifi', body, { headers: unlockHeader() })
  return data as { succeed: boolean; ip?: string; netmask?: string; gateway?: string; dns?: string }
}

export async function setFivegInterface(iface: string) {
  const { data } = await http.put('/hmi/network/fiveg/interface', { interface: iface }, { headers: unlockHeader() })
  return data
}

export async function setFivegAddress(robotIp: string) {
  const { data } = await http.put('/hmi/network/fiveg/address', { robotIp }, { headers: unlockHeader() })
  return data
}

export async function setNetworkPriority(mode: 'wifi' | '5g') {
  const { data } = await http.put('/hmi/network/priority', { mode }, { headers: unlockHeader() })
  return data
}

export async function pingNetwork(iface: string, host: string) {
  const { data } = await http.post('/hmi/network/ping', { iface, host })
  return data as { ok: boolean; received: number; transmitted: number }
}

export async function runAdhoc(flow: Record<string, any>) {
  const { data } = await http.post('/hmi/run-adhoc', flow)
  return data as { succeed: boolean; flowId: string }
}

export type LocalizationMode = '2d' | '3d'

export interface VehicleMapItem {
  id?: string
  name: string
  mapEntry?: string
  dimension?: LocalizationMode
  format?: 'legacy-2d' | 'schema2-3d'
  compatible?: boolean
  projectId?: string
  projectName?: string
  pointcloudSizeBytes?: number
  localization?: { format_version: number; map_id: string; version: number; coordinate_frame: string } | null
  displayName: string
  sizeBytes: number
  updatedAt: number
  header: string
  mapRes: number
  unit: 'mm' | 'm'
  widthM: number
  heightM: number
  numPoints: number
  pointCount: number
  pathPointCount: number
  goalCount: number
  dockCount: number
  chargeCount: number
  areaCount: number
  valid: boolean
  isConfigured: boolean
  isLoaded: boolean
  needsLoc3dReload?: boolean
  thumbUrl: string
}

export interface VehicleMapListResponse {
  available: boolean
  reason: string
  dir: string
  configuredName: string
  loadedName: string
  localizationMode?: LocalizationMode
  configuredCompatible?: boolean
  syncState: 'synced' | 'mismatch' | 'config_only' | 'partial' | 'unknown'
  vehicleOnline: boolean
  items: VehicleMapItem[]
}

export interface VehicleMapDocument {
  id?: string
  name: string
  mapEntry?: string
  dimension?: LocalizationMode
  format?: 'legacy-2d' | 'schema2-3d'
  displayName: string
  projectName?: string
  updatedAt: number
  sizeBytes: number
  isConfigured: boolean
  isLoaded: boolean
  needsLoc3dReload?: boolean
  map2dFromLocalization?: { txMm: number; tyMm: number; yawRad: number }
  data: Record<string, any>
}

import type { LocalizationStateSnapshot } from '@/stores/robot'

export interface VehicleMapActivation {
  succeed: boolean
  accepted?: boolean
  switchId?: string
  id?: string
  name?: string
  targetName?: string
  targetProjectName?: string
  targetProjectPath?: string
  oldEpoch?: number
  dimension?: LocalizationMode
  localizationMode?: LocalizationMode
  reloaded: boolean
  vehicleOnline?: boolean
  sameMap?: boolean
  needRelocalizeHint?: boolean
  indexSaved?: boolean
  loc3dReloaded?: boolean
  loc3dSwitchPending?: boolean
  loc3dMessage?: string
  status?: 'reloaded' | 'loading' | 'index_save_failed' | 'saved_offline'
  error?: string
  message: string
}

export interface LocalizationStateResponse {
  succeed: boolean
  vehicleOnline: boolean
  localizationMode: LocalizationMode
  mapName: string
  configuredName: string
  state: LocalizationStateSnapshot
}

export interface AutoLocalizeCandidate {
  rank: number
  poseX: number
  poseY: number
  poseTh: number
  score: number
  inlierRatio: number
  meanErrorMm: number
  coverage: number
  eigRatio: number
  clearanceMm: number
  lineAmbiguous: boolean
  /** 对齐后主激光轮廓点 [x0, y0, x1, y1, ...]（地图全局 mm） */
  previewPoints: number[]
}

export interface AutoLocalizeVerification {
  converged: boolean
  reason: string
  message: string
  appliedPose: { target: 'pose'; poseX: number; poseY: number; poseTh: number }
  localizationState?: LocalizationStateSnapshot | null
  score?: number | null
  scorePct?: number | null
  alarm?: string
  elapsedMs: number
  ts: number
}

export interface AutoLocalizeResponse {
  succeed: boolean
  status: 'succeeded' | 'needs_confirm' | 'no_match' | 'verify_failed'
  verifyFailed?: boolean
  sessionId?: string
  mapName?: string
  localizationMode?: LocalizationMode
  matched?: boolean
  decision?: 'auto_apply' | 'needs_confirm' | 'no_match'
  decisionReason?: string
  margin?: number
  laserPointCount?: number
  usedPointCount?: number
  mapObsCount?: number
  elapsedMs?: number
  candidates?: AutoLocalizeCandidate[]
  appliedCandidateIndex?: number
  appliedPose?: { target: 'pose'; poseX: number; poseY: number; poseTh: number }
  verification?: AutoLocalizeVerification
  error?: string
  message: string
}

export interface VehicleMapModeResponse {
  succeed?: boolean
  mode: LocalizationMode
  localizationMode: LocalizationMode
  configuredName: string
  loadedName: string
  configuredCompatible: boolean
  vehicleOnline: boolean
  message?: string
}

export async function listVehicleMaps(): Promise<VehicleMapListResponse> {
  const { data } = await http.get('/hmi/maps')
  return data
}

export async function getVehicleMapMode(): Promise<VehicleMapModeResponse> {
  const { data } = await http.get('/hmi/maps/mode')
  return data
}

export async function setVehicleMapMode(mode: LocalizationMode): Promise<VehicleMapModeResponse> {
  const { data } = await http.put('/hmi/maps/mode', { mode }, { headers: unlockHeader() })
  return data
}

export async function getVehicleMapDocument(name: string): Promise<VehicleMapDocument> {
  const { data } = await http.get(`/hmi/maps/${encodeURIComponent(name)}`)
  return data
}

export async function fetchVehicleMapThumbnailBlob(
  name: string,
  theme: 'light' | 'dark',
  version?: string
): Promise<Blob> {
  const { data } = await http.get(`/hmi/maps/${encodeURIComponent(name)}/thumbnail`, {
    params: version ? { theme, v: version } : { theme },
    responseType: 'blob'
  })
  return data as Blob
}

export type PointPickProfile = {
  enabled: boolean
  mode: 'blind' | 'vision'
  approach_point: string | null
  observe_height: number | null
  entry_height: number | null
  extend_pos: number | null
  post_lift_height: number | null
}

export type PointPlaceProfile = {
  enabled: boolean
  approach_point: string | null
  pre_drop_height: number | null
  extend_pos: number | null
  drop_height: number | null
}

export type PointCraftProfile = {
  aliases?: string[]
  pick: PointPickProfile
  place: PointPlaceProfile
}

export type MapPointProfilesResponse = {
  succeed: boolean
  version: number
  mapName: string
  updatedAtMs: number
  points: Record<string, PointCraftProfile>
}

export async function getActiveMapPointProfiles(): Promise<MapPointProfilesResponse> {
  const { data } = await http.get('/hmi/active-point-profiles')
  return data as MapPointProfilesResponse
}

export async function getVehicleMapPointProfiles(name: string): Promise<MapPointProfilesResponse> {
  const { data } = await http.get(`/hmi/maps/${encodeURIComponent(name)}/point-profiles`)
  return data as MapPointProfilesResponse
}

export async function saveVehicleMapPointProfiles(
  name: string,
  points: Record<string, PointCraftProfile>
): Promise<MapPointProfilesResponse> {
  const { data } = await http.put(
    `/hmi/maps/${encodeURIComponent(name)}/point-profiles`,
    { points },
    { headers: unlockHeader() }
  )
  return data as MapPointProfilesResponse
}

export async function saveVehicleMap(
  name: string,
  mapData: Record<string, any>,
  options: {
    reload?: boolean
    reload3d?: boolean
    map2dFromLocalization?: { txMm: number; tyMm: number; yawRad: number }
    pointProfiles?: Record<string, PointCraftProfile>
  } = {}
) {
  const { data } = await http.put(
    `/hmi/maps/${encodeURIComponent(name)}`,
    {
      data: mapData,
      reload: !!options.reload,
      ...(options.reload3d ? { reload3d: true } : {}),
      ...(options.map2dFromLocalization ? { map2dFromLocalization: options.map2dFromLocalization } : {}),
      ...(options.pointProfiles !== undefined ? { pointProfiles: options.pointProfiles } : {})
    },
    { headers: unlockHeader() }
  )
  return data as {
    succeed: boolean
    name: string
    displayName: string
    updatedAt: number
    sizeBytes: number
    backupCreated: boolean
    isActive: boolean
    isConfigured: boolean
    isLoaded: boolean
    transformChanged?: boolean
    needsLoc3dReload?: boolean
    map2dFromLocalization?: { txMm: number; tyMm: number; yawRad: number }
    reloaded?: boolean
    reloadError?: string
    reloadMessage?: string
    activation?: VehicleMapActivation
  }
}

export async function saveVehicleMapAs(
  name: string,
  mapData: Record<string, any>,
  options: {
    overwrite?: boolean
    activate?: boolean
    sourceMap?: string
    pointProfiles?: Record<string, PointCraftProfile>
  } = {}
) {
  const { data } = await http.post(
    '/hmi/maps',
    {
      name,
      data: mapData,
      overwrite: !!options.overwrite,
      activate: !!options.activate,
      ...(options.sourceMap ? { sourceMap: options.sourceMap } : {}),
      ...(options.pointProfiles !== undefined ? { pointProfiles: options.pointProfiles } : {})
    },
    { headers: unlockHeader() }
  )
  return data as {
    succeed: boolean
    name: string
    displayName: string
    updatedAt: number
    sizeBytes: number
    isActive: boolean
    isConfigured?: boolean
    isLoaded?: boolean
    reloaded?: boolean
    reloadError?: string
    reloadMessage?: string
    activation?: VehicleMapActivation
  }
}

export async function activateVehicleMap(
  name: string,
  options: { reload3d?: boolean } = {}
): Promise<VehicleMapActivation> {
  const { data } = await http.post(
    `/hmi/maps/${encodeURIComponent(name)}/activate`,
    options.reload3d ? { reload3d: true } : {},
    { headers: unlockHeader(), timeout: 30000 }
  )
  return data
}

export async function getLocalizationState(refresh = false): Promise<LocalizationStateResponse> {
  const { data } = await http.get('/hmi/maps/localization-state', {
    params: refresh ? { refresh: 1 } : undefined,
    timeout: 10000
  })
  return data
}

export async function runAutoLocalize(mode: 'auto' | 'preview' = 'auto'): Promise<AutoLocalizeResponse> {
  const { data } = await http.post('/hmi/localize/auto', { mode }, { timeout: 25000 })
  return data
}

export async function confirmAutoLocalize(sessionId: string, candidateIndex: number): Promise<AutoLocalizeResponse> {
  const { data } = await http.post('/hmi/localize/auto/confirm', { sessionId, candidateIndex }, { timeout: 25000 })
  return data
}

export async function saveVehicleMapIndex(name: string): Promise<{
  succeed: boolean
  indexSaved: boolean
  name: string
  message: string
}> {
  const { data } = await http.post(
    '/hmi/maps/save-index',
    { name },
    { headers: unlockHeader(), timeout: 20000 }
  )
  return data
}

export async function publishMappingDraft(body: {
  draftId: string
  targetName: string
  overwrite?: boolean
  activate?: boolean
}) {
  const { data } = await http.post('/hmi/maps/publish-draft', body, { headers: unlockHeader() })
  return data as {
    succeed: boolean
    name: string
    displayName: string
    reloaded?: boolean
    reloadError?: string
    reloadMessage?: string
    activation?: VehicleMapActivation
  }
}

export async function publish3dMappingDraft(body: {
  draftId: string
  assetId?: string
  overwrite?: boolean
  activate?: boolean
}) {
  const { data } = await http.post('/hmi/maps/publish-3d', body, { headers: unlockHeader(), timeout: 180000 })
  return data as {
    succeed: boolean
    assetId: string
    name: string
    projectId: string
    projectFile: string
    indexFile: string
    relativeEntry: string
    activated: boolean
    selectedName: string
    localization: { format_version: number; map_id: string; version: number; coordinate_frame: string }
    files: string[]
    reloaded?: boolean
    reloadError?: string
    reloadMessage?: string
    activation?: VehicleMapActivation
  }
}

export async function listDeployed3dMaps() {
  const { data } = await http.get('/hmi/maps/3d')
  return data as {
    available: boolean
    dir: string
    indexFile: string
    selectedName: string
    items: Array<{
      assetId: string
      name: string
      projectId: string
      projectFile: string
      relativeEntry: string
      isSelected: boolean
      updatedAt: number
    }>
  }
}
