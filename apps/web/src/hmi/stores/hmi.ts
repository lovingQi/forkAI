import { defineStore } from 'pinia'
import { getHmiFaultCatalog, getHmiSettings, verifyHmiPassword, type HmiSettings } from '@/hmi/api/hmi'
import type { FaultCatalogEntry } from '@/utils/faults'

export type WakeRuntimeState = 'off' | 'standby' | 'replying' | 'listening' | 'speaking' | 'recognizing'

interface WakeHooks {
  pauseForPtt: () => void
  resumeAfterPtt: () => void
  sleepNow: () => void
}

let wakeHooks: WakeHooks | null = null

const DEFAULTS: HmiSettings = {
  theme: 'light',
  volume: 80,
  idleSeconds: 60,
  standbyPoint: null,
  hasPassword: false,
  wakeEnabled: true,
  wakeWord: '你好玖物',
  wakeSensitivity: 'medium',
  wakeContinuousSeconds: 15
}

export const useHmiStore = defineStore('hmi', {
  state: () => ({
    settings: { ...DEFAULTS } as HmiSettings,
    unlockToken: '' as string,
    unlockExpiresAt: 0,
    voiceOpen: false,
    faultDrawerOpen: false,
    autoLocalizeOpen: false,
    autoLocalizeAutoStart: false,
    faultCatalog: {} as Record<string, FaultCatalogEntry>,
    idle: false,
    wakeState: 'off' as WakeRuntimeState,
    wakeHint: '' as string,
    wakeAvailable: false,
    wakeError: '' as string
  }),
  getters: {
    canEdit(state): boolean {
      if (!state.settings.hasPassword) return true
      return !!state.unlockToken && state.unlockExpiresAt > Date.now()
    }
  },
  actions: {
    registerWakeHooks(hooks: WakeHooks | null) {
      wakeHooks = hooks
    },
    pauseWakeForPtt() {
      wakeHooks?.pauseForPtt()
    },
    resumeWakeAfterPtt() {
      wakeHooks?.resumeAfterPtt()
    },
    sleepWake() {
      wakeHooks?.sleepNow()
    },
    openAutoLocalize(autoStart = false) {
      this.autoLocalizeAutoStart = autoStart
      this.autoLocalizeOpen = true
    },
    closeAutoLocalize() {
      this.autoLocalizeOpen = false
      this.autoLocalizeAutoStart = false
    },
    async loadSettings() {
      this.settings = { ...DEFAULTS, ...(await getHmiSettings()) }
      this.applyTheme()
    },
    async loadFaultCatalog() {
      try {
        this.faultCatalog = await getHmiFaultCatalog()
      } catch {
        /* 离线或旧后端回退内置核心字典 */
      }
    },
    applyTheme() {
      const theme = this.settings.theme === 'dark' ? 'dark' : 'light'
      document.documentElement.dataset.hmiTheme = theme
      document.documentElement.classList.toggle('dark', theme === 'dark')
    },
    async verifyPassword(password: string) {
      const res = await verifyHmiPassword(password)
      this.unlockToken = res.token
      this.unlockExpiresAt = res.expiresAt
      return res
    },
    onEvent(payload: Partial<HmiSettings>) {
      this.settings = { ...this.settings, ...payload }
      if (payload.theme) this.applyTheme()
    }
  }
})
