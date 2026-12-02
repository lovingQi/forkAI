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
    interfaces: Array<{ device: string }>
    needPick: boolean
    ssid: string
    hasPassword: boolean
    method: 'manual' | 'auto' | null
    ip: string
    netmask: string
    gateway: string
    dns: string
    unfinished: boolean
  }
  fiveg: {
    interface: string
    interfaces: Array<{ device: string; address: string }>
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
  ip: string
  netmask: string
  gateway: string
  dns: string
}) {
  const { data } = await http.put('/hmi/network/wifi', body, { headers: unlockHeader() })
  return data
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
