/** 车载屏接口。写操作自动带解锁凭证。 */
import { http } from '@/api/http'
import { useHmiStore } from '@/hmi/stores/hmi'

function unlockHeader(): Record<string, string> {
  try {
    const token = useHmiStore().unlockToken
    return token ? { 'X-Hmi-Unlock': token } : {}
  } catch {
    return {}
  }
}

export interface HmiSettings {
  theme: 'light' | 'dark'
  volume: number
  idleSeconds: number
  standbyPoint: string | null
  hasPassword: boolean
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

export async function runAdhoc(flow: Record<string, any>) {
  const { data } = await http.post('/hmi/run-adhoc', flow)
  return data as { succeed: boolean; flowId: string }
}
