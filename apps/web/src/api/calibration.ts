import { http } from '@/api/http'

export interface CalibrationStepSpec {
  id: string
  group: 'chassis' | 'laser2d' | 'lidar3d' | 'fork'
  name: string
  short: string
  onlyModel?: string
  needsLaser2dNode?: boolean
  needsLidar3dPose?: boolean
  utterance: string
  params: string[]
  effect: 'immediate' | 'auto_cal_enable' | 'restart_urobot'
  estSec: number
  space: string
  summary: string
}

export interface CalibrationParamMeta {
  label: string
  unit: string
  warnDelta: number
  effect: 'immediate' | 'auto_cal_enable' | 'restart_urobot'
  stepId: string
}

export interface CalibrationDiffItem {
  key: string
  label: string
  unit: string
  before: number
  after: number
  delta: number
  warn: boolean
  effect: string
  effectLabel: string
  stepId: string
}

export interface Lidar3dMetrics {
  kind?: 'yaw' | 'se2'
  ok?: boolean
  applied?: boolean
  measured_bias_deg?: number
  yaw_std_deg?: number
  dir_diff_deg?: number
  valid_runs?: number
  used_runs?: number
  total_runs?: number
  trans_change_x_m?: number
  trans_change_y_m?: number
  rot_rms_m?: number
  rot_dir_diff_m?: number
  cur_x_m?: number
  cur_y_m?: number
  cur_yaw_deg?: number
  cur_delta_x_m?: number
  cur_delta_y_m?: number
  cur_delta_yaw_deg?: number
  old_delta_yaw_deg?: number
  new_delta_x_m?: number
  new_delta_y_m?: number
  new_delta_yaw_deg?: number
  reject_reason?: string
}

export interface VehicleCalibrationSnapshot {
  available?: boolean
  running?: boolean
  phase?: 'idle' | 'running' | 'succeeded' | 'failed' | 'stopped' | string
  state?: string
  active_step?: string
  sub_phase?: string
  progress_pct?: number
  countdown_sec?: number
  retry_count?: number
  retry_max?: number
  dry_run?: boolean
  pending_lidar3d_apply?: boolean
  pending_lidar3d_kind?: string
  fail_code?: string
  fail_reason?: string
  metrics?: {
    front_offset_deg?: number
    back_offset_deg?: number
    loc_dis_mm?: number
    odom_dis_mm?: number
    run_index?: number
    run_total?: number
    direction?: string
    fork_extend_times?: number
    fork_retract_times?: number
    fork_total?: number
    fork_max_zero_pos?: number
    fork_max_extend_pos?: number
    lidar3d?: Lidar3dMetrics
  }
  readiness?: {
    laser2d_node_ready?: boolean
    lidar3d_pose_ready?: boolean
    lidar3d_pose_age_ms?: number
    auto_cal_enable?: boolean
    fork_cal_available?: boolean
  }
}

export interface CalibrationSessionState {
  sessionId: string
  phase: 'idle' | 'running' | 'succeeded' | 'stopped' | 'failed' | string
  running: boolean
  steps: string[]
  stepStates: Record<string, string>
  currentStep: string
  currentIndex: number
  voiceAlert: boolean
  dryRun: boolean
  startedAtMs: number
  finishedAtMs: number
  lastVoiceText: string
  lastVoiceAtMs: number
  failCode: string
  failReason: string
  diff: CalibrationDiffItem[]
  canRollback: boolean
  rolledBack: boolean
  restartRequired: boolean
}

export interface CalibrationStatusResponse {
  vehicleOnline: boolean
  robotSubType: string
  localizationMode: '2d' | '3d'
  autoMode: boolean | null
  alarm: string
  motor: boolean
  charing?: boolean
  loaded?: boolean
  flowStatus: string
  catalog: CalibrationStepSpec[]
  paramMeta: Record<string, CalibrationParamMeta>
  currentValues: Record<string, number>
  vehicle: VehicleCalibrationSnapshot
  session: CalibrationSessionState
}

export interface CalibrationHistoryItem {
  id: string
  ts: number
  startedAt: number
  durationSec: number
  robotSubType: string
  phase: string
  dryRun: boolean
  steps: string[]
  stepStates: Record<string, string>
  failCode: string
  failReason: string
  diff: CalibrationDiffItem[]
  restartRequired: boolean
}

export async function getCalibrationStatus(): Promise<CalibrationStatusResponse> {
  const { data } = await http.get('/calibration/status')
  return data
}

export async function startCalibration(payload: {
  steps: string[]
  voiceAlert: boolean
  dryRun: boolean
  options?: Record<string, any>
}): Promise<{ succeed: boolean; sessionId?: string; steps?: string[]; error?: string; message?: string }> {
  const { data } = await http.post('/calibration/start', payload)
  return data
}

export async function stopCalibration(reason = 'stopped_by_user'): Promise<{ succeed: boolean; phase?: string }> {
  const { data } = await http.post('/calibration/stop', { reason })
  return data
}

export async function resetCalibration(): Promise<{ succeed: boolean }> {
  const { data } = await http.post('/calibration/reset', {})
  return data
}

export async function applyLidar3dCalibration(): Promise<{ succeed: boolean; restartRequired?: boolean; diff?: CalibrationDiffItem[] }> {
  const { data } = await http.post('/calibration/apply-lidar3d', {})
  return data
}

export async function rollbackCalibration(): Promise<{ succeed: boolean; rolledBack?: boolean }> {
  const { data } = await http.post('/calibration/rollback', {})
  return data
}

export async function getCalibrationHistory(limit = 30): Promise<{ items: CalibrationHistoryItem[] }> {
  const { data } = await http.get('/calibration/history', { params: { limit } })
  return data
}
