<template>
  <div class="boot" :class="{ 'is-intro': phase === 'intro' }">
    <BootIntro v-if="phase === 'intro'" @done="beginCheck" @fallback="beginCheck" />

    <div v-if="phase === 'tls'" class="card tls-card" data-testid="boot-tls-guide">
      <div class="mark">EASYFORK</div>
      <template v-if="tlsProbing">
        <div class="line">[ .. ] 正在检测安全语音通道 (HTTPS)…</div>
      </template>
      <template v-else>
        <h2 class="tls-title">首次使用语音控制 · 安装内网根证书</h2>
        <p class="tls-desc">
          浏览器要求 HTTPS 安全连接才能启用麦克风语音。本设备尚未信任车端内部根证书，按下方两步安装一次后，以后访问车队内所有叉车都将自动进入 HTTPS 并直接开麦。
        </p>

        <div class="os-tabs">
          <button type="button" class="os-tab" :class="{ active: osKind === 'ios' }" @click="osKind = 'ios'">
            iOS / iPad
          </button>
          <button type="button" class="os-tab" :class="{ active: osKind === 'android' }" @click="osKind = 'android'">
            Android
          </button>
          <button type="button" class="os-tab" :class="{ active: osKind === 'desktop' }" @click="osKind = 'desktop'">
            Windows / macOS
          </button>
        </div>

        <ol v-if="osKind === 'ios'" class="tls-steps">
          <li>点击下方「下载根证书」，弹窗点<b>允许</b>下载配置描述文件。</li>
          <li>打开系统 <b>设置 → 通用 → VPN 与设备管理</b> 安装描述文件。</li>
          <li>打开 <b>设置 → 通用 → 关于本机 → 证书信任设置</b>，开启 <b>EasyFork LAN Root CA</b> 完全信任。</li>
        </ol>
        <ol v-else-if="osKind === 'android'" class="tls-steps">
          <li>点击下方「下载根证书」保存 <b>easyfork-ca.crt</b> 到本机。</li>
          <li>打开系统 <b>设置 → 安全（或隐私）→ 加密与凭据 → 安装证书 → CA 证书</b>，选择刚下载的文件即可。</li>
        </ol>
        <ol v-else class="tls-steps">
          <li>点击下方「下载根证书」保存 <b>easyfork-ca.crt</b>。</li>
          <li>Windows 双击安装到<b>受信任的根证书颁发机构</b>；macOS 拖入<b>钥匙串访问（系统）</b>并设为<b>始终信任</b>，然后重启浏览器。</li>
        </ol>

        <div class="tls-actions">
          <el-button v-if="tlsHasCa" type="primary" size="large" @click="downloadCaCert">
            ① 下载根证书 (easyfork-ca.crt)
          </el-button>
          <el-button type="success" size="large" :loading="tlsRechecking" @click="recheckAndEnterHttps">
            ② 已安装并信任，进入 HTTPS
          </el-button>
        </div>

        <p v-if="tlsRecheckMsg" class="tls-warn">{{ tlsRecheckMsg }}</p>

        <div class="tls-footer">
          <button type="button" class="text-link" @click="openHttpsDirectly">仍直接打开 HTTPS</button>
          <span class="dot">·</span>
          <button type="button" class="text-link" @click="skipHttpsGuide">暂不用语音，继续用 HTTP 进入</button>
        </div>
      </template>
    </div>

    <div v-else ref="cardEl" class="card" data-testid="boot-card">
      <div class="mark">EASYFORK</div>
      <div class="line">{{ lines.core }}</div>
      <div class="line">{{ lines.jarvis }}</div>
      <div v-if="lines.driver" class="line" :class="{ fail: driverHasFault }">{{ lines.driver }}</div>
      <div class="line">{{ lines.ros }}</div>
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

const RETRY_INTERVAL_MS = 2000
const SKIP_HTTPS_KEY = 'forkai_skip_https_guide'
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

function detectOs(): 'ios' | 'android' | 'desktop' {
  const ua = navigator.userAgent || ''
  if (/iPad|iPhone|iPod/i.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)) {
    return 'ios'
  }
  if (/Android/i.test(ua)) return 'android'
  return 'desktop'
}

function isSkippedHttps(): boolean {
  try {
    return window.sessionStorage.getItem(SKIP_HTTPS_KEY) === '1'
  } catch {
    return false
  }
}

const isKioskBoot = Boolean(params.get('kiosk') || (consoleStore.isKiosk && consoleStore.kioskToken))
const shouldProbeTls = !window.isSecureContext && !isKioskBoot && !isSkippedHttps()
// 车载屏永远不播放开机动画；后台调试屏仅首次访问该浏览器时播放一次
const shouldPlayIntro = !isKioskBoot && !reduceMotion && !hasSeenIntro()

const phase = ref<'tls' | 'intro' | 'check'>(
  shouldProbeTls ? 'tls' : shouldPlayIntro ? 'intro' : 'check'
)
const tlsProbing = ref(shouldProbeTls)
const tlsRechecking = ref(false)
const tlsRecheckMsg = ref('')
const tlsHasCa = ref(false)
const tlsHttpsOrigin = ref('')
const osKind = ref<'ios' | 'android' | 'desktop'>(detectOs())

const cardEl = ref<HTMLElement | null>(null)
const error = ref('')
const joinExpired = ref(false)
const waiting = ref('')
const lines = reactive({
  core: '[ .. ] core',
  jarvis: '[ .. ] jarvis',
  driver: '',
  ros: '[ .. ] rosbridge'
})
const driverHasFault = ref(false)

let retryTimer: number | null = null
let enterTimer: number | null = null
let inFlight = false
let disposed = false

function buildHttpsTarget(origin: string): string {
  return origin.replace(/\/$/, '') + window.location.pathname + window.location.search + window.location.hash
}

async function probeHttps(origin: string, timeoutMs = 2500): Promise<boolean> {
  const ac = new AbortController()
  const timer = window.setTimeout(() => ac.abort(), timeoutMs)
  try {
    const res = await fetch(`${origin.replace(/\/$/, '')}/api/health`, {
      method: 'GET',
      mode: 'cors',
      cache: 'no-store',
      signal: ac.signal
    })
    return res.ok
  } catch {
    return false
  } finally {
    window.clearTimeout(timer)
  }
}

async function checkLanTls() {
  tlsProbing.value = true
  try {
    const st = await getTlsStatus()
    if (disposed) return
    if (!st.active || !st.port) {
      phase.value = shouldPlayIntro ? 'intro' : 'check'
      if (phase.value === 'check') void run()
      return
    }
    const origin = `https://${window.location.hostname}:${st.port}`
    tlsHttpsOrigin.value = origin
    tlsHasCa.value = Boolean(st.hasCaCert)
    const trusted = await probeHttps(origin)
    if (disposed) return
    if (trusted) {
      window.location.replace(buildHttpsTarget(origin))
      return
    }
    tlsProbing.value = false
  } catch {
    if (disposed) return
    phase.value = shouldPlayIntro ? 'intro' : 'check'
    if (phase.value === 'check') void run()
  }
}

function downloadCaCert() {
  window.location.href = '/api/tls/ca.crt'
}

async function recheckAndEnterHttps() {
  if (!tlsHttpsOrigin.value || tlsRechecking.value) return
  tlsRechecking.value = true
  tlsRecheckMsg.value = ''
  try {
    const ok = await probeHttps(tlsHttpsOrigin.value, 3000)
    if (ok) {
      window.location.replace(buildHttpsTarget(tlsHttpsOrigin.value))
      return
    }
    tlsRecheckMsg.value =
      '暂未检测到根证书生效：请确认已在系统设置中开启完全信任后再试（部分浏览器需完全关闭重开一次）。'
  } finally {
    tlsRechecking.value = false
  }
}

function openHttpsDirectly() {
  if (!tlsHttpsOrigin.value) return
  window.location.href = buildHttpsTarget(tlsHttpsOrigin.value)
}

function skipHttpsGuide() {
  try {
    window.sessionStorage.setItem(SKIP_HTTPS_KEY, '1')
  } catch {
    /* ignore */
  }
  phase.value = 'check'
  void run()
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
        error.value = '扫码凭证已过期或已刷新（安装证书期间可能已超时）。请重新扫车载屏二维码，或直接进入配对页。'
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
      lines.ros = `[ -- ] rosbridge ${check.rosbridge.detail || '二期接入'}`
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
  if (phase.value === 'tls') {
    void checkLanTls()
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
.tls-card {
  font-family: inherit;
  border-radius: 14px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.mark {
  color: var(--hud-accent, #b6ff3b);
  letter-spacing: 0.2em;
  font-size: 28px;
  font-family: var(--hud-mono, Consolas, monospace);
  margin-bottom: 4px;
}
.tls-title {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  color: var(--hud-text, #e8f5ec);
}
.tls-desc {
  margin: 0;
  font-size: 14px;
  line-height: 1.6;
  color: var(--hud-muted, #9fb3a6);
}
.os-tabs {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.os-tab {
  border: 1px solid var(--hud-line, rgba(182, 255, 59, 0.25));
  background: transparent;
  color: var(--hud-muted, #9fb3a6);
  padding: 6px 12px;
  border-radius: 8px;
  font-size: 13px;
  cursor: pointer;
}
.os-tab.active {
  border-color: var(--hud-accent, #b6ff3b);
  color: var(--hud-accent, #b6ff3b);
  background: rgba(182, 255, 59, 0.1);
  font-weight: 700;
}
.tls-steps {
  margin: 0;
  padding-left: 20px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 14px;
  line-height: 1.55;
  color: var(--hud-text, #e8f5ec);
}
.tls-actions {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 4px;
}
.tls-actions :deep(.el-button) {
  width: 100%;
  margin-left: 0;
}
.tls-warn {
  margin: 0;
  font-size: 13px;
  line-height: 1.5;
  color: var(--hud-warn, #ffc53d);
}
.tls-footer {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  margin-top: 4px;
  font-size: 13px;
  color: var(--hud-muted, #9fb3a6);
}
.text-link {
  border: 0;
  background: transparent;
  color: var(--hud-muted, #9fb3a6);
  text-decoration: underline;
  cursor: pointer;
  padding: 2px 4px;
  font-size: 13px;
}
.text-link:hover {
  color: var(--hud-text, #e8f5ec);
}
.dot {
  opacity: 0.5;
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
