<template>
  <div class="app-root">
    <header v-if="route.name !== 'boot' && !isHmi" class="app-header" :class="{ 'is-mobile': isMobile }">
      <div class="brand">
        <span class="brand-mark">
          <i class="brand-dot" aria-hidden="true" />
          EASYFORK
        </span>
        <span v-if="isMobile" class="conn-dot" :class="{ ok: robot.connected }" :title="robot.connected ? '车端已连接' : '车端未连接'" />
        <span v-if="isMobile && robot.isManualMode" data-testid="mobile-manual-pill" class="mobile-manual-pill">手动</span>
        <span v-if="isMobile && session.iAmHolder" class="mobile-site-pill">现场 {{ remainMin }}m</span>
        <span class="brand-sub">玖物智能叉车</span>
      </div>

      <!-- 手机端紧凑顶栏：急停常驻 + 状态与现场锁抽屉 -->
      <div v-if="isMobile" class="meta mobile-meta">
        <ConsoleThemeSwitcher compact icon-only />
        <template v-if="session.paired">
          <el-button size="small" @click="mobileMenuOpen = true">
            {{ session.iAmHolder ? '现场/状态' : '状态' }}
          </el-button>
          <EstopButton />
        </template>
        <el-tag v-else :type="robot.connected ? 'success' : 'danger'" size="small" effect="dark">
          {{ robot.connected ? '在线' : '离线' }}
        </el-tag>
      </div>

      <!-- 桌面 / 平板顶栏 -->
      <div v-else class="meta">
        <span class="veh">{{ session.vehicleId || '未选车' }}</span>
        <el-tag :type="robot.connected ? 'success' : 'danger'" size="small" effect="dark">
          {{ robot.connected ? '车端已连接' : '车端未连接' }}
        </el-tag>
        <el-tag
          v-if="robot.connected && robot.autoMode !== null"
          data-testid="header-auto-mode"
          :type="robot.isManualMode ? 'warning' : 'success'"
          size="small"
          :effect="robot.isManualMode ? 'dark' : 'plain'"
        >
          {{ robot.isManualMode ? '手动模式' : '自动模式' }}
        </el-tag>
        <el-tag :type="session.paired ? 'success' : 'warning'" size="small">
          {{ session.paired ? '已配对' : '未配对' }}
        </el-tag>
        <el-tag v-if="session.iAmHolder" type="success" size="small">
          现场 {{ remainMin }} 分钟
        </el-tag>
        <template v-if="session.paired">
          <el-button size="small" @click="openSite">现场解锁</el-button>
          <el-button v-if="session.iAmHolder" size="small" @click="endSite">结束现场</el-button>
          <el-button v-if="consoleStore.isKiosk" size="small" @click="joinVisible = true">手机接入</el-button>
          <el-button
            v-if="consoleStore.isKiosk && !session.iAmHolder && session.siteHolderId"
            size="small"
            type="warning"
            @click="reclaim"
          >
            收回控制权
          </el-button>
          <el-button v-if="showHudToggle && !isTablet" size="small" @click="trace.hudVisible = !trace.hudVisible">HUD</el-button>
        </template>
        <ConsoleThemeSwitcher :compact="isTablet" />
        <EstopButton v-if="session.paired" />
      </div>
    </header>

    <div class="app-body" :class="{ 'nav-bottom': navBottom }">
      <AppNav v-if="showNav && !navBottom && !isHmi" />
      <main class="app-main" :class="{ 'is-dash': isDash, 'is-boot': route.name === 'boot', 'is-hmi': isHmi }">
        <router-view />
      </main>
      <AppNav v-if="showNav && navBottom && !isHmi" />
    </div>

    <el-dialog v-model="siteVisible" title="现场授权 · SITE AUTHORIZATION" width="min(420px, 92vw)" class="auth-dialog">
      <p>车端一次性码：<strong class="auth-code">{{ session.siteCode }}</strong></p>
      <p class="auth-hint">输入 6 位现场码或扫码 nonce 获取点动权</p>
      <el-input v-model="siteInput" placeholder="输入现场码或使用扫码 nonce" />
      <template #footer>
        <el-button @click="siteVisible = false">取消</el-button>
        <el-button v-if="consoleStore.isKiosk" type="primary" @click="unlockLocal(false)">本屏解锁</el-button>
        <el-button type="primary" @click="doUnlock(false)">解锁</el-button>
        <el-button v-if="canForce" type="warning" @click="doUnlock(true)">强制抢占</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="joinVisible" title="手机接入" width="min(420px, 92vw)">
      <QrJoinPanel v-if="joinVisible" />
    </el-dialog>

    <el-drawer
      v-model="mobileMenuOpen"
      direction="ttb"
      size="auto"
      title="车端状态与现场控制"
      class="mobile-status-drawer"
    >
      <div class="m-drawer-body">
        <div class="m-kv">
          <span>车辆编号</span>
          <strong>{{ session.vehicleId || '未选车' }}</strong>
          <span>车端通信</span>
          <el-tag :type="robot.connected ? 'success' : 'danger'" size="small" effect="dark">
            {{ robot.connected ? '车端已连接' : '车端未连接' }}
          </el-tag>
          <span>手自动模式</span>
          <el-tag
            :type="robot.autoMode === null ? 'info' : robot.isManualMode ? 'warning' : 'success'"
            size="small"
            :effect="robot.isManualMode ? 'dark' : 'plain'"
          >
            {{ robot.autoMode === null ? '未知' : robot.isManualMode ? '手动模式' : '自动模式' }}
          </el-tag>
          <span>配对状态</span>
          <el-tag :type="session.paired ? 'success' : 'warning'" size="small">
            {{ session.paired ? '已配对' : '未配对' }}
          </el-tag>
          <span>现场点动权</span>
          <el-tag :type="session.iAmHolder ? 'success' : 'info'" size="small">
            {{ session.iAmHolder ? `已持有（剩余 ${remainMin} 分钟）` : '未持有' }}
          </el-tag>
        </div>
        <div class="m-theme-box">
          <span class="m-theme-lbl">界面主题</span>
          <div class="m-theme-pills">
            <button
              v-for="t in consoleTheme.themes"
              :key="t.id"
              type="button"
              class="m-theme-pill"
              :class="{ active: consoleTheme.theme === t.id }"
              @click="consoleTheme.setTheme(t.id)"
            >
              <span
                class="m-theme-dot"
                :style="{ background: `linear-gradient(135deg, ${t.bgSwatch} 50%, ${t.swatch} 50%)` }"
              />
              <span>{{ t.label }}</span>
            </button>
          </div>
        </div>
        <div class="m-actions">
          <el-button type="primary" @click="mobileMenuOpen = false; openSite()">现场解锁</el-button>
          <el-button v-if="session.iAmHolder" @click="mobileMenuOpen = false; endSite()">结束现场</el-button>
          <el-button v-if="consoleStore.isKiosk" @click="mobileMenuOpen = false; joinVisible = true">手机接入</el-button>
          <el-button
            v-if="consoleStore.isKiosk && !session.iAmHolder && session.siteHolderId"
            type="warning"
            @click="mobileMenuOpen = false; reclaim()"
          >
            收回控制权
          </el-button>
        </div>
        <p class="m-note">提示：界面急停为软件急停，不替代物理急停按钮。</p>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import AppNav from '@/components/AppNav.vue'
import ConsoleThemeSwitcher from '@/components/ConsoleThemeSwitcher.vue'
import EstopButton from '@/components/EstopButton.vue'
import QrJoinPanel from '@/components/QrJoinPanel.vue'
import { useConsoleStore } from '@/stores/console'
import { useConsoleThemeStore } from '@/stores/consoleTheme'
import { useRobotStore } from '@/stores/robot'
import { useSessionStore } from '@/stores/session'
import { useTraceStore } from '@/stores/trace'

const robot = useRobotStore()
const session = useSessionStore()
const consoleStore = useConsoleStore()
const consoleTheme = useConsoleThemeStore()
const trace = useTraceStore()
const route = useRoute()
const router = useRouter()
const siteVisible = ref(false)
const siteInput = ref('')
const joinVisible = ref(false)
const mobileMenuOpen = ref(false)
const now = ref(Date.now())
const viewportWidth = ref(window.innerWidth)
const navBottom = computed(() => viewportWidth.value < 1024)
const isMobile = computed(() => viewportWidth.value < 768)
const isTablet = computed(() => viewportWidth.value >= 768 && viewportWidth.value < 1200)
let tick: number | null = null

const remainMin = computed(() => {
  if (!session.siteExpiresAt) return 0
  return Math.max(0, Math.round((session.siteExpiresAt - now.value) / 60000))
})
const showNav = computed(
  () => session.paired && consoleStore.setupCompleted === true && !['boot', 'pair', 'welcome', 'setup'].includes(String(route.name))
)
const isDash = computed(() => route.name === 'dashboard')
const isHmi = computed(() => route.path.startsWith('/hmi'))
const showHudToggle = computed(() => route.name === 'dashboard')
const canForce = computed(() => consoleStore.isKiosk || !!consoleStore.status?.allowRemoteForce)

watch(
  isHmi,
  (inHmi) => {
    if (!inHmi) consoleTheme.syncDom()
  },
  { immediate: true }
)

function onResize() {
  viewportWidth.value = window.innerWidth
  if (viewportWidth.value >= 768) mobileMenuOpen.value = false
}
function openSite(nonce = '') {
  session.refreshSite().catch(() => {})
  if (typeof nonce === 'string' && nonce) siteInput.value = nonce
  siteVisible.value = true
}
function onOpenSite(ev: Event) {
  const detail = (ev as CustomEvent).detail
  openSite(typeof detail === 'string' ? detail : '')
}

async function doUnlock(force: boolean) {
  try {
    const codeOrNonce = siteInput.value.trim() || undefined
    const body = codeOrNonce?.length === 6
      ? { code: codeOrNonce, force }
      : { nonce: codeOrNonce || session.siteNonce, force }
    const r = await session.doUnlock(body)
    if (r === 'held') {
      const allowed = session.lastHeldCanForce !== null ? session.lastHeldCanForce : canForce.value
      if (!allowed) {
        ElMessage.warning(
          session.lastHeldIsLocal ? '当前由车载屏持有控制权，请到车载屏释放' : '请到车载屏收回，或等待对方释放'
        )
        return
      }
      await ElMessageBox.confirm('其他设备持有点动权，是否抢占？', '确认', {
        type: 'warning',
        confirmButtonText: '确定',
        cancelButtonText: '取消'
      })
      const r2 = await session.doUnlock({ ...body, force: true })
      if (r2 === 'held') {
        ElMessage.warning(
          session.lastHeldIsLocal ? '当前已由车载屏持有控制权，无法抢占' : '控制权仍被其他设备占用'
        )
        return
      }
    }
    siteVisible.value = false
    ElMessage.success('现场已解锁')
  } catch (e: any) {
    if (e === 'cancel' || e === 'close') return
    ElMessage.error(e?.response?.data?.error || e?.message || '解锁失败')
  }
}

async function unlockLocal(force: boolean) {
  try {
    const r = await session.doUnlock({ local: true, force })
    if (r === 'held') {
      await ElMessageBox.confirm('其他设备持有点动权，是否抢占？', '确认', {
        type: 'warning',
        confirmButtonText: '确定',
        cancelButtonText: '取消'
      })
      await session.doUnlock({ local: true, force: true })
    }
    siteVisible.value = false
    ElMessage.success('现场已解锁')
  } catch (e: any) {
    if (e === 'cancel' || e === 'close') return
    ElMessage.error(e?.response?.data?.error || e?.message || '解锁失败')
  }
}

async function reclaim() {
  try {
    await ElMessageBox.confirm('收回后，对方会立即失去控制。', '收回控制权', {
      type: 'warning',
      confirmButtonText: '确定',
      cancelButtonText: '取消'
    })
    await session.doUnlock({ local: true, force: true })
    ElMessage.success('已收回控制权')
  } catch (e: any) {
    if (e === 'cancel' || e === 'close') return
    ElMessage.error(e?.response?.data?.error || e?.message || '收回失败')
  }
}

async function endSite() {
  await session.doEndSite()
  ElMessage.success('已结束现场模式')
}

async function onUnpaired() {
  const kiosk = consoleStore.isKiosk ? consoleStore.kioskToken : ''
  session.logout()
  robot.disconnectWs()
  if (kiosk) {
    try {
      await session.pairAsLocal(kiosk)
      await robot.loadInitial()
      robot.connectWs()
      await consoleStore.loadStatus().catch(() => {})
      return
    } catch {
      consoleStore.clearKiosk()
    }
  }
  await router.replace('/pair')
}

onMounted(async () => {
  tick = window.setInterval(() => {
    now.value = Date.now()
  }, 10000)
  window.addEventListener('resize', onResize)
  window.addEventListener('forkai-unpaired', onUnpaired)
  window.addEventListener('forkai-open-site', onOpenSite)
  session.applyQueryParams()
  if (session.paired) {
    session.connectEvents()
    try {
      await session.refreshSite()
      await robot.loadInitial()
      robot.connectWs()
      await consoleStore.loadStatus()
    } catch {
      session.logout()
    }
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  window.removeEventListener('forkai-unpaired', onUnpaired)
  window.removeEventListener('forkai-open-site', onOpenSite)
  if (tick) clearInterval(tick)
  robot.disconnectWs()
})
</script>

<style>
html,
body,
#app {
  margin: 0;
  height: 100%;
  background: var(--hud-bg, #050806);
  color: var(--hud-text, #e8f5e1);
  font-family: var(--hud-sans, 'PingFang SC', 'Microsoft YaHei', sans-serif);
}
.app-root {
  height: 100%;
  display: flex;
  flex-direction: column;
}
.app-header {
  min-height: 52px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 16px;
  background: var(--hud-header-bg, var(--hud-bg-2));
  color: var(--hud-text);
  border-bottom: 1px solid var(--hud-line);
  z-index: 5;
  transition: background-color 180ms ease, border-color 180ms ease, color 180ms ease;
}
.brand { display: flex; align-items: center; gap: 10px; min-width: 0; }
.brand-mark {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-family: var(--hud-mono, Consolas, monospace);
  font-weight: 800;
  letter-spacing: 0.14em;
  color: var(--hud-brand-text, var(--hud-accent));
  white-space: nowrap;
}
.brand-dot {
  width: 8px;
  height: 8px;
  border-radius: 2px;
  background: var(--hud-brand-dot, var(--hud-accent));
  flex: none;
}
.brand-sub { color: var(--hud-muted, #7f8f84); font-size: 13px; white-space: nowrap; }
.conn-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--hud-danger, #ff4d4f);
  flex-shrink: 0;
}
.conn-dot.ok { background: #22c55e; }
.mobile-site-pill {
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 999px;
  border: 1px solid rgba(34, 197, 94, 0.55);
  color: #4ade80;
  white-space: nowrap;
}
.mobile-manual-pill {
  font-size: 11px;
  font-weight: 700;
  padding: 2px 6px;
  border-radius: 999px;
  border: 1px solid rgba(245, 158, 11, 0.7);
  background: rgba(245, 158, 11, 0.18);
  color: #fbbf24;
  white-space: nowrap;
}
.veh { font-family: var(--hud-mono, Consolas, monospace); font-size: 12px; white-space: nowrap; }
.meta { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; justify-content: flex-end; }
.mobile-meta { flex-wrap: nowrap; gap: 6px; flex-shrink: 0; }
.app-header.is-mobile {
  height: 52px;
  min-height: 52px;
  padding: 0 10px;
  gap: 8px;
}
.m-drawer-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-bottom: 6px;
}
.m-kv {
  display: grid;
  grid-template-columns: 84px 1fr;
  gap: 8px 12px;
  align-items: center;
  font-size: 13px;
}
.m-kv span { color: var(--hud-muted, #7f8f84); }
.m-theme-box {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.m-theme-lbl {
  font-size: 12px;
  color: var(--hud-muted);
}
.m-theme-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.m-theme-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  border-radius: var(--hud-radius-sm, 6px);
  border: 1px solid var(--hud-line);
  background: var(--hud-surface-inset);
  color: var(--hud-text);
  font-size: 12px;
  cursor: pointer;
}
.m-theme-pill.active {
  border-color: var(--hud-accent);
  background: var(--hud-accent-soft);
  color: var(--hud-accent);
  font-weight: 600;
}
.m-theme-dot {
  width: 11px;
  height: 11px;
  border-radius: 50%;
  border: 1px solid var(--hud-line-strong);
}
.m-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.m-actions .el-button { margin-left: 0; }
.m-note {
  margin: 0;
  font-size: 12px;
  color: var(--hud-danger, #ff4d4f);
}
@media (max-width: 1199px) {
  .brand-sub { display: none; }
  .app-header { padding: 4px 12px; min-height: 48px; }
}
.app-body { flex: 1; min-height: 0; display: flex; }
.app-body.nav-bottom { flex-direction: column; }
.app-main { flex: 1; min-width: 0; min-height: 0; padding: 12px; display: flex; flex-direction: column; }
@media (max-width: 767px) {
  .app-main { padding: 6px; }
}
.app-main.is-dash { padding: 0; }
.app-main.is-boot { padding: 0; }
.app-main.is-hmi { padding: 0; }
.app-main > * { flex: 1; min-height: 0; }
.auth-code {
  font-family: var(--hud-mono, Consolas, monospace);
  letter-spacing: 0.14em;
  color: var(--hud-accent, #b6ff3b);
}
.auth-hint { color: var(--hud-muted, #7f8f84); font-size: 13px; }
</style>
