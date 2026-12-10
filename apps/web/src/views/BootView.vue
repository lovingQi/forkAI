<template>
  <div class="boot" :class="{ 'is-intro': phase === 'intro' }">
    <BootIntro v-if="phase === 'intro'" @done="beginCheck" @fallback="beginCheck" />
    <div ref="cardEl" class="card" data-testid="boot-card">
      <div class="mark">EASYFORK</div>
      <div class="line">{{ lines.core }}</div>
      <div class="line">{{ lines.jarvis }}</div>
      <div class="line">{{ lines.ros }}</div>
      <p v-if="waiting" class="wait">{{ waiting }}</p>
      <p v-if="error" class="fail">{{ error }}</p>
      <el-button v-if="error" @click="run">重试</el-button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { getSelfCheck } from '@/api/console'
import BootIntro from '@/components/boot/BootIntro.vue'
import { useConsoleStore } from '@/stores/console'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'

const RETRY_INTERVAL_MS = 2000

const router = useRouter()
const consoleStore = useConsoleStore()
const session = useSessionStore()
const robot = useRobotStore()
const params = new URLSearchParams(window.location.search)
const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
const phase = ref<'intro' | 'check'>(reduceMotion ? 'check' : 'intro')
const cardEl = ref<HTMLElement | null>(null)
const error = ref('')
const waiting = ref('')
const lines = reactive({
  core: '[ .. ] core',
  jarvis: '[ .. ] jarvis',
  ros: '[ .. ] rosbridge'
})

let retryTimer: number | null = null
let enterTimer: number | null = null
let inFlight = false
let disposed = false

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
      await robot.loadInitial()
      robot.connectWs()
    } catch {
      /* 车端未就绪时主页仍可打开 */
    }
    try {
      await consoleStore.loadStatus()
    } catch {
      /* 控制台限值拉取失败时后续进入页面再重试 */
    }
  }
  consoleStore.finishBoot()
  stripAuthQuery()
  const raw = router.currentRoute.value.query.next
  const next = typeof raw === 'string' ? raw : ''
  const safe = next.startsWith('/') && !next.startsWith('//') && !next.startsWith('/boot')
  await router.replace(safe ? next : session.paired ? '/' : '/pair')
}

async function run() {
  if (inFlight || disposed) return
  inFlight = true
  clearTimers()
  error.value = ''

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

    try {
      const check = await getSelfCheck()
      consoleStore.selfcheck = check
      lines.core = check.core.ok ? '[ OK ] core' : '[WAIT] core 等待启动...'
      lines.jarvis = check.jarvis.ok
        ? `[ OK ] jarvis ${check.jarvis.latencyMs ?? 0}ms`
        : '[WAIT] jarvis 等待启动...'
      lines.ros = `[ -- ] rosbridge ${check.rosbridge.detail || '二期接入'}`
      if (!check.ok) {
        waiting.value = '等待启动...'
        scheduleRetry()
        return
      }
    } catch {
      lines.core = '[WAIT] core 等待启动...'
      lines.jarvis = '[ .. ] jarvis'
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
  if (phase.value === 'check') return
  cardEl.value?.removeAttribute('style')
  phase.value = 'check'
  void run()
}

onMounted(() => {
  if (phase.value === 'check') void run()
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
}
.mark {
  color: var(--hud-accent, #b6ff3b);
  letter-spacing: 0.2em;
  font-size: 28px;
  margin-bottom: 16px;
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
}
</style>
