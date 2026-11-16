import { defineStore } from 'pinia'
import { getHmiSettings, verifyHmiPassword, type HmiSettings } from '@/hmi/api/hmi'

const DEFAULTS: HmiSettings = {
  theme: 'light',
  volume: 80,
  idleSeconds: 60,
  standbyPoint: null,
  hasPassword: false
}

export const useHmiStore = defineStore('hmi', {
  state: () => ({
    settings: { ...DEFAULTS } as HmiSettings,
    unlockToken: '' as string,
    unlockExpiresAt: 0,
    voiceOpen: false,
    idle: false
  }),
  getters: {
    canEdit(state): boolean {
      if (!state.settings.hasPassword) return true
      return !!state.unlockToken && state.unlockExpiresAt > Date.now()
    }
  },
  actions: {
    async loadSettings() {
      this.settings = { ...DEFAULTS, ...(await getHmiSettings()) }
      this.applyTheme()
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
