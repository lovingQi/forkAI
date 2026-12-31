import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

export type ConsoleThemeId = 'slate' | 'light' | 'titanium' | 'warm' | 'tactical'

export interface ConsoleThemeMeta {
  id: ConsoleThemeId
  label: string
  fullLabel: string
  mode: 'dark' | 'light'
  swatch: string
  bgSwatch: string
  desc: string
}

export const CONSOLE_THEMES: readonly ConsoleThemeMeta[] = [
  {
    id: 'slate',
    label: '深空蓝',
    fullLabel: '深空石墨蓝',
    mode: 'dark',
    swatch: '#3b82f6',
    bgSwatch: '#0b101b',
    desc: '现代机器人工程暗色'
  },
  {
    id: 'light',
    label: '精密白',
    fullLabel: '精密工业白',
    mode: 'light',
    swatch: '#2563eb',
    bgSwatch: '#e9eff6',
    desc: '承接 HMI 玖物深海蓝'
  },
  {
    id: 'titanium',
    label: '钛灰橙',
    fullLabel: '钛灰工程橙',
    mode: 'dark',
    swatch: '#ff6b1a',
    bgSwatch: '#131417',
    desc: '哑光钛灰工业仪表风'
  },
  {
    id: 'warm',
    label: '暖白工坊',
    fullLabel: '包豪斯暖白工坊',
    mode: 'light',
    swatch: '#e8531e',
    bgSwatch: '#f1efe9',
    desc: '温润低眩光瑞士极简'
  },
  {
    id: 'tactical',
    label: '战术黑绿',
    fullLabel: '战术终端黑绿',
    mode: 'dark',
    swatch: '#b6ff3b',
    bgSwatch: '#050806',
    desc: '经典高对比荧光终端'
  }
] as const

const THEME_STORAGE_KEY = 'forkai_console_theme'
const NAV_COLLAPSED_KEY = 'forkai_console_nav_collapsed'
const DEFAULT_THEME: ConsoleThemeId = 'slate'

const VALID_THEME_IDS = new Set<string>(CONSOLE_THEMES.map((t) => t.id))

function readStoredTheme(): ConsoleThemeId {
  try {
    const raw = window.localStorage.getItem(THEME_STORAGE_KEY)
    if (raw && VALID_THEME_IDS.has(raw)) return raw as ConsoleThemeId
  } catch {
    /* 忽略隐私模式或禁用存储 */
  }
  return DEFAULT_THEME
}

function readStoredCollapsed(): boolean {
  try {
    return window.localStorage.getItem(NAV_COLLAPSED_KEY) === '1'
  } catch {
    return false
  }
}

export function getConsoleThemeMeta(id: ConsoleThemeId): ConsoleThemeMeta {
  return CONSOLE_THEMES.find((t) => t.id === id) || CONSOLE_THEMES[0]
}

export function applyConsoleThemeToDom(id: ConsoleThemeId): void {
  if (typeof document === 'undefined') return
  const root = document.documentElement
  const meta = getConsoleThemeMeta(id)
  root.dataset.consoleTheme = meta.id
  if (!root.hasAttribute('data-hmi-theme')) {
    root.classList.toggle('dark', meta.mode === 'dark')
  }
}

/** 启动阶段同步执行，避免挂载前出现主题闪烁 */
export function initConsoleTheme(): ConsoleThemeId {
  const initial = readStoredTheme()
  applyConsoleThemeToDom(initial)
  return initial
}

export const useConsoleThemeStore = defineStore('consoleTheme', () => {
  const theme = ref<ConsoleThemeId>(readStoredTheme())
  const navCollapsed = ref<boolean>(readStoredCollapsed())

  const currentMeta = computed(() => getConsoleThemeMeta(theme.value))
  const isLight = computed(() => currentMeta.value.mode === 'light')

  function setTheme(next: ConsoleThemeId) {
    if (!VALID_THEME_IDS.has(next)) return
    theme.value = next
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, next)
    } catch {
      /* 忽略存储异常 */
    }
    applyConsoleThemeToDom(next)
  }

  function syncDom() {
    applyConsoleThemeToDom(theme.value)
  }

  function setNavCollapsed(collapsed: boolean) {
    navCollapsed.value = collapsed
    try {
      window.localStorage.setItem(NAV_COLLAPSED_KEY, collapsed ? '1' : '0')
    } catch {
      /* 忽略存储异常 */
    }
  }

  function toggleNavCollapsed() {
    setNavCollapsed(!navCollapsed.value)
  }

  applyConsoleThemeToDom(theme.value)

  return {
    theme,
    themes: CONSOLE_THEMES,
    currentMeta,
    isLight,
    navCollapsed,
    setTheme,
    syncDom,
    setNavCollapsed,
    toggleNavCollapsed
  }
})
