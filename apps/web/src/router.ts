import { createRouter, createWebHashHistory } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useConsoleStore } from '@/stores/console'
import { useSessionStore } from '@/stores/session'

const CHUNK_RELOAD_KEY = 'forkai_chunk_reload_ts'
const CHUNK_RELOAD_COOLDOWN_MS = 15_000

function isChunkLoadError(err: unknown): boolean {
  const msg = String((err as { message?: unknown })?.message || err || '')
  return /Failed to fetch dynamically imported module|Importing a module script failed|Unable to preload CSS|error loading dynamically imported module|Loading chunk|ChunkLoadError/i.test(
    msg
  )
}

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/boot', name: 'boot', component: () => import('@/views/BootView.vue') },
    { path: '/pair', name: 'pair', component: () => import('@/views/PairView.vue') },
    { path: '/welcome', name: 'welcome', component: () => import('@/views/WelcomeView.vue') },
    { path: '/setup', name: 'setup', component: () => import('@/views/SetupWizard.vue') },
    { path: '/', name: 'dashboard', component: () => import('@/views/Dashboard.vue') },
    { path: '/mapping', name: 'mapping', component: () => import('@/views/MapsWorkspaceView.vue') },
    { path: '/control', name: 'control', component: () => import('@/views/ControlView.vue') },
    { path: '/params', name: 'params', component: () => import('@/views/ParamsView.vue') },
    { path: '/calibration', name: 'calibration', component: () => import('@/views/CalibrationView.vue') },
    { path: '/diagnosis', name: 'diagnosis', component: () => import('@/views/DiagnosisView.vue') },
    { path: '/flow', name: 'flow', component: () => import('@/views/FlowEditor.vue') },
    { path: '/history', name: 'history', component: () => import('@/views/HistoryView.vue') },
    {
      path: '/hmi',
      component: () => import('@/hmi/HmiLayout.vue'),
      children: [
        { path: '', name: 'hmi-home', component: () => import('@/hmi/views/HmiHome.vue'), meta: { title: '首页' } },
        { path: 'quick', name: 'hmi-quick', component: () => import('@/hmi/views/HmiQuickTask.vue'), meta: { title: '快速下发' } },
        { path: 'tasks', name: 'hmi-tasks', component: () => import('@/hmi/views/HmiTaskList.vue'), meta: { title: '任务清单' } },
        { path: 'tasks/new', name: 'hmi-task-new', component: () => import('@/hmi/views/HmiTaskEditor.vue'), meta: { title: '自定义任务' } },
        { path: 'tasks/:id', name: 'hmi-task-edit', component: () => import('@/hmi/views/HmiTaskEditor.vue'), meta: { title: '编辑任务' } },
        { path: 'manual', name: 'hmi-manual', component: () => import('@/hmi/views/HmiManual.vue'), meta: { title: '手动操作' } },
        { path: 'history', name: 'hmi-history', component: () => import('@/hmi/views/HmiHistory.vue'), meta: { title: '任务记录' } },
        { path: 'settings/:section?', name: 'hmi-settings', component: () => import('@/hmi/views/HmiSettings.vue'), meta: { title: '更多设置' } },
        { path: 'maps', name: 'hmi-maps', component: () => import('@/hmi/views/HmiMaps.vue'), meta: { title: '地图管理' } },
        { path: 'calibration', name: 'hmi-calibration', component: () => import('@/hmi/views/HmiCalibration.vue'), meta: { title: '车辆标定' } }
      ]
    }
  ]
})

router.beforeEach(async (to) => {
  const session = useSessionStore()
  const consoleStore = useConsoleStore()
  if (!consoleStore.booted) {
    if (to.name !== 'boot') return { name: 'boot', query: { next: to.fullPath } }
    return true
  }
  if (to.name === 'boot') return true
  if (!session.paired) {
    if (to.name !== 'pair') return { name: 'pair' }
    return true
  }
  if (consoleStore.setupCompleted === null) {
    try {
      await consoleStore.loadSetup()
    } catch {
      session.logout()
      return { name: 'pair' }
    }
  }
  const done = consoleStore.setupCompleted === true
  if (!done) {
    if (consoleStore.isKiosk) {
      if (to.name !== 'welcome' && to.name !== 'setup') return { name: 'welcome' }
      return true
    }
    if (to.name !== 'setup') return { name: 'setup' }
    return true
  }
  const home = consoleStore.isKiosk ? 'hmi-home' : 'dashboard'
  if (to.name === 'pair' || to.name === 'welcome' || to.name === 'boot') return { name: home }
  if (to.name === 'setup' && to.query.rerun !== '1') return { name: home }
  const onHmi = to.path.startsWith('/hmi')
  if (consoleStore.isKiosk && !onHmi) return { name: 'hmi-home' }
  if (!consoleStore.isKiosk && onHmi) return { name: 'dashboard' }
  return true
})

router.onError((err, to) => {
  console.error('[forkai] router navigation error:', err)
  if (isChunkLoadError(err)) {
    const targetHash = to?.fullPath ? `#${to.fullPath}` : window.location.hash
    let lastReload = 0
    try {
      lastReload = Number(window.sessionStorage.getItem(CHUNK_RELOAD_KEY) || 0)
    } catch {
      lastReload = 0
    }
    const now = Date.now()
    if (!lastReload || now - lastReload > CHUNK_RELOAD_COOLDOWN_MS) {
      try {
        window.sessionStorage.setItem(CHUNK_RELOAD_KEY, String(now))
      } catch {
        /* 忽略隐私模式存储限制 */
      }
      if (targetHash && window.location.hash !== targetHash) {
        window.location.hash = targetHash
      }
      window.location.reload()
      return
    }
    ElMessage.error('页面资源加载失败，请检查与车端的连接后刷新重试')
    return
  }
  const msg = (err as { message?: string })?.message || String(err || '未知错误')
  ElMessage.error(`页面切换失败：${msg}`)
})

export default router
