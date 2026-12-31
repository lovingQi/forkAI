import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, pairViaUI } from '../helpers'

const EXPECTED_THEMES = [
  { id: 'slate', label: '深空蓝', dark: true },
  { id: 'light', label: '精密白', dark: false },
  { id: 'titanium', label: '钛灰橙', dark: true },
  { id: 'warm', label: '暖白工坊', dark: false },
  { id: 'tactical', label: '战术黑绿', dark: true }
] as const

test('用例27：后台调试屏 5 套主题一键切换、侧栏方案A文案与展开折叠交互反馈', async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await ensureSetupCompleted(request)
  await pairViaUI(page)

  // 1. 校验方案 A 的 8 个侧栏标签和分组
  const nav = page.getByTestId('app-nav')
  await expect(nav).toBeVisible()
  for (const text of ['运行调度', '建图操控', '工程运维']) {
    await expect(nav).toContainText(text)
  }
  const expectedLinks = [
    { id: 'dashboard', label: '监控总览', short: '监控', url: /#\/$/ },
    { id: 'flow', label: '任务编排', short: '编排', url: /#\/flow/ },
    { id: 'history', label: '任务记录', short: '记录', url: /#\/history/ },
    { id: 'mapping', label: '地图管理', short: '地图', url: /#\/mapping/ },
    { id: 'control', label: '手动遥控', short: '遥控', url: /#\/control/ },
    { id: 'params', label: '参数配置', short: '参数', url: /#\/params/ },
    { id: 'calibration', label: '车辆标定', short: '标定', url: /#\/calibration/ },
    { id: 'diagnosis', label: '故障诊断', short: '诊断', url: /#\/diagnosis/ }
  ]
  for (const item of expectedLinks) {
    await expect(page.getByTestId(`nav-item-${item.id}`)).toContainText(item.label)
  }
  await expect(page.getByTestId('nav-item-dashboard')).toHaveAttribute('aria-current', 'page')

  // 2. 校验鼠标悬停非当前项有明确的视觉反馈（背景色/边框/文字颜色变化）
  const targetNav = page.getByTestId('nav-item-mapping')
  const beforeHover = await targetNav.evaluate((el) => {
    const cs = getComputedStyle(el)
    return { bg: cs.backgroundColor, color: cs.color, border: cs.borderColor }
  })
  await targetNav.hover()
  const afterHover = await targetNav.evaluate((el) => {
    const cs = getComputedStyle(el)
    return { bg: cs.backgroundColor, color: cs.color, border: cs.borderColor }
  })
  expect(afterHover.bg !== beforeHover.bg || afterHover.color !== beforeHover.color).toBeTruthy()

  // 3. 校验 5 套主题全部可一键切换，DOM 属性与 html.dark 正确联动
  const switcher = page.getByTestId('console-theme-switcher')
  for (const t of EXPECTED_THEMES) {
    await switcher.click()
    await page.getByTestId(`console-theme-option-${t.id}`).click()
    await expect(switcher).toContainText(t.label)
    const state = await page.evaluate(() => ({
      consoleTheme: document.documentElement.dataset.consoleTheme,
      hasDark: document.documentElement.classList.contains('dark')
    }))
    expect(state.consoleTheme).toBe(t.id)
    expect(state.hasDark).toBe(t.dark)
  }

  // 切换至精密白并验证刷新后持久化
  await switcher.click()
  await page.getByTestId('console-theme-option-light').click()
  await page.reload()
  await expect(page.getByTestId('console-theme-switcher')).toContainText('精密白')
  expect(await page.evaluate(() => document.documentElement.dataset.consoleTheme)).toBe('light')
  expect(await page.evaluate(() => document.documentElement.classList.contains('dark'))).toBe(false)

  // 4. 校验侧栏一键折叠为窄轨（宽度缩小、短名显示、悬停 Tooltip 弹出、刷新持久化）
  const expandedBox = await nav.boundingBox()
  expect(expandedBox).not.toBeNull()
  expect(expandedBox!.width).toBeGreaterThan(170)

  await page.getByTestId('nav-collapse-toggle').click()
  await expect(nav).toHaveClass(/collapsed/)
  await expect(page.getByTestId('nav-item-mapping')).toContainText('地图')
  await page.waitForTimeout(260)
  const collapsedBox = await nav.boundingBox()
  expect(collapsedBox).not.toBeNull()
  expect(collapsedBox!.width).toBeLessThan(90)

  // 折叠态悬停弹出气泡提示
  await page.getByTestId('nav-item-mapping').hover()
  await expect(page.locator('.nav-rail-tooltip')).toContainText('地图管理')

  // 刷新后折叠态持久化
  await page.reload()
  await expect(page.getByTestId('app-nav')).toHaveClass(/collapsed/)

  // 恢复展开并切回故障诊断验证页面标题一致
  await page.getByTestId('nav-collapse-toggle').click()
  await expect(page.getByTestId('app-nav')).not.toHaveClass(/collapsed/)
  await page.getByRole('link', { name: '故障诊断' }).click()
  await expect(page).toHaveURL(/#\/diagnosis/)
  await expect(page.locator('h1')).toContainText('故障诊断')
})

test('用例27b：手机端视口（390×844）主题切换、底部图标导航与关键页无横向溢出', async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await ensureSetupCompleted(request)
  await pairViaUI(page)

  // 顶栏精简主题图标可打开并切至精密白
  await page.getByTestId('console-theme-switcher').click()
  await page.getByTestId('console-theme-option-light').click()
  expect(await page.evaluate(() => document.documentElement.dataset.consoleTheme)).toBe('light')

  // 手机端状态抽屉包含 5 套主题快选按钮
  await page.getByRole('button', { name: /状态/ }).click()
  const drawer = page.locator('.mobile-status-drawer')
  await expect(drawer).toBeVisible()
  await drawer.getByRole('button', { name: '钛灰橙' }).click()
  expect(await page.evaluate(() => document.documentElement.dataset.consoleTheme)).toBe('titanium')
  await page.keyboard.press('Escape')

  // 算力与模型卡片在手机端不再挤成 5 列（应为 2 列，卡片宽度 >= 140px）
  await page.getByRole('tab', { name: '算力' }).click()
  const firstCardBox = await page.locator('.model-frame .card').first().boundingBox()
  expect(firstCardBox).not.toBeNull()
  expect(firstCardBox!.width).toBeGreaterThan(140)

  // 任务编排页在手机端不撑爆屏宽，且画布宽度充满视口
  await page.getByTestId('nav-item-flow').click()
  await expect(page).toHaveURL(/#\/flow/)
  const flowOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  expect(flowOverflow).toBeLessThanOrEqual(2)
  const canvasBox = await page.locator('.flow-editor .canvas').boundingBox()
  expect(canvasBox).not.toBeNull()
  expect(canvasBox!.width).toBeGreaterThan(320)
  expect(canvasBox!.height).toBeGreaterThan(240)
})
