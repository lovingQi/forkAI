import { defineStore } from 'pinia'
import {
  getConsoleStatus,
  getSetup,
  type ConsoleStatus,
  type SelfCheck
} from '@/api/console'

import { useRobotStore } from '@/stores/robot'

const KIOSK_FLAG = 'forkai_is_kiosk'
const KIOSK_TOKEN = 'forkai_kiosk_token'

localStorage.removeItem(KIOSK_FLAG)
localStorage.removeItem(KIOSK_TOKEN)

export const useConsoleStore = defineStore('console', {
  state: () => ({
    booted: false,
    isKiosk: sessionStorage.getItem(KIOSK_FLAG) === '1',
    kioskToken: sessionStorage.getItem(KIOSK_TOKEN) || '',
    setupCompleted: null as boolean | null,
    selfcheck: null as SelfCheck | null,
    status: null as ConsoleStatus | null,
    joinNotice: '',
    joinSerial: 0
  }),
  actions: {
    setKiosk(token: string) {
      this.isKiosk = true
      this.kioskToken = token
      sessionStorage.setItem(KIOSK_FLAG, '1')
      sessionStorage.setItem(KIOSK_TOKEN, token)
    },
    clearKiosk() {
      this.isKiosk = false
      this.kioskToken = ''
      sessionStorage.removeItem(KIOSK_FLAG)
      sessionStorage.removeItem(KIOSK_TOKEN)
    },
    finishBoot() {
      this.booted = true
    },
    async loadSetup() {
      const setup = await getSetup()
      this.setupCompleted = !!setup.completed
      return setup
    },
    async loadStatus() {
      this.status = await getConsoleStatus()
      if (this.status?.directDriver) {
        useRobotStore().applyDirectDriver(this.status.directDriver)
      }
      return this.status
    },
    onEvent(msg: any) {
      if (!msg || !msg.type) return
      if (msg.type === 'console_state' && msg.payload) {
        this.status = { ...(this.status || {}), ...msg.payload } as ConsoleStatus
      }
      if (msg.type === 'console_estop') {
        if (this.status) this.status = { ...this.status, estopLatched: true }
        void this.loadStatus().catch(() => {})
      }
      if (msg.type === 'join_consumed') {
        this.joinSerial += 1
        this.joinNotice = '手机已接入'
      }
      if (msg.type === 'setup_changed') {
        this.setupCompleted = !!msg.payload?.completed
      }
    }
  }
})
