<template>
  <div class="boot" :class="{ 'is-intro': phase === 'intro' }">
    <BootIntro v-if="phase === 'intro'" @done="beginCheck" @fallback="beginCheck" />

    <div ref="cardEl" class="card" data-testid="boot-card">
      <div class="mark">EASYFORK</div>
      <div class="line">{{ lines.core }}</div>
      <div class="line">{{ lines.jarvis }}</div>
      <div v-if="lines.driver" class="line" :class="{ fail: driverHasFault }">{{ lines.driver }}</div>
      <p v-if="waiting" class="wait">{{ waiting }}</p>
      <p v-if="error" class="fail">{{ error }}</p>
      <div v-if="error" class="boot-actions">
        <el-button v-if="joinExpired" type="primary" @click="goPair">直接进入配对页</el-button>
        <el-button v-else @click="run">重试</el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { getSelfCheck, getTlsStatus } from '@/api/console'
import BootIntro from '@/components/boot/BootIntro.vue'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import { buildHttpsTarget, probeHttps, resolveHttpsOrigin } from '@/utils/tls'

const RETRY_INTERVAL_MS = 2000
const INTRO_SEEN_KEY = 'forkai_intro_seen'

const router = useRouter()
const consoleStore = useConsoleStore()
const session = useSessionStore()
const robot = useRobotStore()
const params = new URLSearchParams(window.location.search)
const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches

function hasSeenIntro(): boolean {
  try {
    return window.localStorage.getItem(INTRO_SEEN_KEY) === '1'
  } catch {
    return false
  }
}

function markIntroSeen() {
  try {
    window.localStorage.setItem(INTRO_SEEN_KEY, '1')
  } catch {
    /* 隐私模式或只读存储忽略 */
  }
}

const isKioskBoot = Boolean(params.get('kiosk') || (consoleStore.isKiosk && consoleStore.kioskToken))
const shouldProbeTls = !window.isSecureContext && !isKioskBoot
// 车载屏永远不播放开机动画；后台调试屏仅首次访问该浏览器时播放一次
const shouldPlayIntro = !isKioskBoot && !reduceMotion && !hasSeenIntro()

const phase = ref<'intro' | 'check'>(
  !shouldProbeTls && shouldPlayIntro ? 'intro' : 'check'
)

const cardEl = ref<HTMLElement | null>(null)
const error = ref('')
const joinExpired = ref(false)
const waiting = ref('')
const lines = reactive({
  core: '[ .. ] core',
  jarvis: '[ .. ] jarvis',
  driver: ''
})
const driverHasFault = ref(false)

let retryTimer: number | null = null
let enterTimer: number | null = null
let inFlight = false
let disposed = false

/**
 * 静默探测本机是否已信任车端局域网 HTTPS 证书：
 * - 已信任：在核销一次性扫码 ticket 前无感切到 HTTPS，进去直接可开麦；
 * - 未信任：不弹窗、不拦截，直接按 HTTP 继续完成扫码配对进入主页（仅用语音时再按需引导安装证书）。
 */
async function trySilentHttpsUpgrade(): Promise<boolean> {
  try {
    const st = await getTlsStatus()
    if (disposed || !st.active || !st.port) return false
    const origin = resolveHttpsOrigin(st.port)
    const trusted = await probeHttps(origin, 1200)
    if (disposed || !trusted) return false
    window.location.replace(buildHttpsTarget(origin))
    return true
  } catch {
    return false
  }
}

function clearTimers() {
  if (retryTimer !== null) {
    window.clearTimeout(retryTimer)
    retryTimer = null
  }
  if (enterTimer !== null) {
    window.clearTimeout(enterTimer)
    enterTimer = null
  }
}

function scheduleRetry() {
  if (disposed) return
  clearTimers()
  retryTimer = window.setTimeout(() => {
    retryTimer = null
    void run()
  }, RETRY_INTERVAL_MS)
}

function stripAuthQuery() {
  const url = new URL(window.location.href)
  url.searchParams.delete('kiosk')
  url.searchParams.delete('join')
  const search = url.searchParams.toString()
  window.history.replaceState({}, '', url.pathname + (search ? `?${search}` : '') + url.hash)
}

async function enter() {
  if (session.paired) {
    try {
      await consoleStore.loadSetup()
    } catch {
      /* 守卫会再取一次 */
    }
    session.connectEvents()
    try {
      await consoleStore.loadStatus()
    } catch {
      /* 控制台限值与直连驱动快照拉取失败时后续进入页面再重试 */
    }
    // 不阻塞等待 jarvis-g：立即建 WS 后台重连，同时异步拉一次初始状态（jarvis 上线后 WS 也会自动补拉）
    robot.connectWs()
    void robot.loadInitial().catch(() => {})
  }
  consoleStore.finishBoot()
  stripAuthQuery()
  const raw = router.currentRoute.value.query.next
  const next = typeof raw === 'string' ? raw : ''
  const safe = next.startsWith('/') && !next.startsWith('//') && !next.startsWith('/boot')
  await router.replace(safe ? next : session.paired ? '/' : '/pair')
}

function goPair() {
  params.delete('join')
  stripAuthQuery()
  joinExpired.value = false
  error.value = ''
  void run()
}

async function run() {
  if (inFlight || disposed) return
  inFlight = true
  clearTimers()
  error.value = ''
  joinExpired.value = false

  const urlKiosk = params.get('kiosk') || ''
  const storedKiosk = consoleStore.isKiosk ? consoleStore.kioskToken : ''
  const kiosk = urlKiosk || storedKiosk
  const join = params.get('join')

  try {
    try {
      if (kiosk) {
        const same = consoleStore.isKiosk && consoleStore.kioskToken === kiosk && session.paired
        if (!same) await session.pairAsLocal(kiosk)
        consoleStore.setKiosk(kiosk)
      } else if (join && !session.paired) {
        await session.pairByJoin(join)
      }
    } catch (e: any) {
      const status = e?.response?.status
      const errCode = e?.response?.data?.error
      if (errCode === 'invalid_kiosk') {
        waiting.value = ''
        error.value = '车载屏口令无效'
        if (kiosk) consoleStore.clearKiosk()
        return
      }
      if (errCode === 'invalid_ticket') {
        waiting.value = ''
        joinExpired.value = true
        params.delete('join')
        stripAuthQuery()
        error.value = '扫码凭证已过期或已刷新，请重新扫车载屏二维码，或直接进入配对页。'
        return
      }
      if (status && status >= 400 && status < 500) {
        waiting.value = ''
        error.value = '接入失败'
        return
      }
      lines.core = '[WAIT] core 等待启动...'
      waiting.value = '等待启动...'
      scheduleRetry()
      return
    }

    // 车载屏上电后只要 forkai-core 完成本机配对即秒进首页，不等待 jarvis-g 启动
    if (kiosk) {
      lines.core = '[ OK ] core'
      lines.jarvis = '[ .. ] jarvis 后台连接中'
      waiting.value = ''
      if (!disposed) void enter()
      return
    }

    try {
      const check = await getSelfCheck()
      consoleStore.selfcheck = check
      if (check.directDriver) {
        robot.applyDirectDriver(check.directDriver)
        const dd = robot.directDriver
        if (dd?.connected) {
          const batStr = dd.battery != null ? ` · 电量 ${dd.battery}%` : ''
          if (dd.activeFaults.length > 0) {
            driverHasFault.value = true
            const codes = dd.activeFaults.map((f) => f.code).join(', ')
            lines.driver = `[WARN] 底层驱动直连故障: ${codes}${batStr}`
          } else {
            driverHasFault.value = false
            lines.driver = `[ OK ] 底层驱动直连${dd.systemStatus ? ` (${dd.systemStatus})` : ''}${batStr}`
          }
        } else {
          driverHasFault.value = false
          lines.driver = ''
        }
      }
      lines.core = check.core.ok ? '[ OK ] core' : '[WAIT] core 等待启动...'
      lines.jarvis = check.jarvis.ok
        ? `[ OK ] jarvis ${check.jarvis.latencyMs ?? 0}ms`
        : '[WAIT] jarvis 等待启动...'
      // 后台调试屏（PC/手机）在 jarvis-g 未启动时继续停在自检页等待并自动重试
      if (!check.ok) {
        waiting.value = '等待启动...'
        scheduleRetry()
        return
      }
    } catch {
      lines.core = '[WAIT] core 等待启动...'
      lines.jarvis = '[ .. ] jarvis'
      lines.driver = ''
      driverHasFault.value = false
      waiting.value = '等待启动...'
      scheduleRetry()
      return
    }

    waiting.value = ''
    enterTimer = window.setTimeout(() => {
      enterTimer = null
      if (!disposed) void enter()
    }, 700)
  } finally {
    inFlight = false
  }
}

function beginCheck() {
  if (!isKioskBoot) markIntroSeen()
  if (phase.value === 'check') return
  cardEl.value?.removeAttribute('style')
  phase.value = 'check'
  void run()
}

onMounted(() => {
  if (shouldProbeTls) {
    void trySilentHttpsUpgrade().then((upgraded) => {
      if (disposed || upgraded) return
      if (shouldPlayIntro) {
        phase.value = 'intro'
      } else {
        void run()
      }
    })
  } else if (phase.value === 'check') {
    void run()
  }
})

onBeforeUnmount(() => {
  disposed = true
  clearTimers()
})
</script>

<style scoped>
.boot {
  height: 100%;
  display: grid;
  place-items: center;
  position: relative;
  padding: 16px;
  box-sizing: border-box;
}
.boot.is-intro .card {
  opacity: 0;
  pointer-events: none;
}
.card {
  width: min(560px, 92vw);
  padding: 28px;
  border: 1px solid var(--hud-line-strong, rgba(182, 255, 59, 0.55));
  font-family: var(--hud-mono, Consolas, monospace);
  background: var(--hud-bg, #050806);
  box-sizing: border-box;
}
.mark {
  color: var(--hud-accent, #b6ff3b);
  letter-spacing: 0.2em;
  font-size: 28px;
  font-family: var(--hud-mono, Consolas, monospace);
  margin-bottom: 4px;
}
.line {
  margin: 6px 0;
}
.wait {
  margin-top: 14px;
  color: var(--hud-accent, #b6ff3b);
}
.fail {
  color: var(--hud-danger, #ff4d4f);
  line-height: 1.5;
}
.boot-actions {
  margin-top: 12px;
  display: flex;
  gap: 10px;
}
</style>
