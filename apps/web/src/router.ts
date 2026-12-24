import { createRouter, createWebHashHistory } from 'vue-router'
import { useConsoleStore } from '@/stores/console'
import { useSessionStore } from '@/stores/session'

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
        { path: 'maps', name: 'hmi-maps', component: () => import('@/hmi/views/HmiMaps.vue'), meta: { title: '地图管理' } }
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

export default router
