import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, pairViaUI, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例22：车载屏任务记录双Tab与后台任务记录可视化看板/Trace快照/清理', async ({ page, request }) => {
  test.setTimeout(120_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)

  const started = await request.post('/api/pair/start')
  const code = (await started.json()).code as string
  const confirmed = await request.post('/api/pair/confirm', { data: { code } })
  const token = (await confirmed.json()).pairToken as string
  const authHeaders = { Authorization: `Bearer ${token}` }

  // 创建一条 2 步搬运任务流（导航 + 栈板取货）并跑通，生成包含步骤耗时与 Trace 快照的新记录
  const tag = Date.now() % 100000
  const okFlowName = `历史验证搬运${tag}`
  const cancelFlowName = `历史验证取消${tag}`

  const createdOk = await request.post('/api/flows', {
    headers: authHeaders,
    data: {
      name: okFlowName,
      meta: { source: 'backend' },
      nodes: [
        { id: 'n1', type: 'auto_drive', params: { goal_name: 'p1' }, pos: { x: 80, y: 80 } },
        { id: 'n2', type: 'get_pallet', params: { get_pallet: true, observe_height: 95, get_pallet_height: 95, lift_height: 95 }, pos: { x: 320, y: 80 } }
      ],
      edges: [{ from: 'n1', to: 'n2', on: 'success' }]
    }
  })
  expect(createdOk.ok()).toBeTruthy()
  const okFlowId = (await createdOk.json()).id as string

  const createdCancel = await request.post('/api/flows', {
    headers: authHeaders,
    data: {
      name: cancelFlowName,
      meta: { source: 'hmi' },
      nodes: [{ id: 'n1', type: 'wait', params: { time: 30 }, pos: { x: 80, y: 80 } }],
      edges: []
    }
  })
  expect(createdCancel.ok()).toBeTruthy()
  const cancelFlowId = (await createdCancel.json()).id as string

  try {
    // 1. 执行成功流程并等待落盘
    const s1 = await request.post(`/api/flows/${okFlowId}/start`, { headers: authHeaders })
    expect(s1.ok()).toBeTruthy()
    await expect
      .poll(async () => (await (await request.get('/api/flow-engine/status', { headers: authHeaders })).json()).flowStatus, {
        timeout: 30_000
      })
      .toBe('succeeded')

    // 2. 启动等待流程后立即取消，验证取消原因落盘
    const s2 = await request.post(`/api/flows/${cancelFlowId}/start`, { headers: authHeaders })
    expect(s2.ok()).toBeTruthy()
    await expect
      .poll(async () => (await (await request.get('/api/flow-engine/status', { headers: authHeaders })).json()).flowStatus, {
        timeout: 8_000
      })
      .toBe('running')
    const c2 = await request.post('/api/flow-engine/cancel', { headers: authHeaders })
    expect(c2.ok()).toBeTruthy()
    await expect
      .poll(async () => (await (await request.get('/api/flow-engine/status', { headers: authHeaders })).json()).flowStatus, {
        timeout: 8_000
      })
      .toBe('cancelled')

    // 3. 车载屏 HMI：检查执行记录双 Tab、全状态可展开、无动车与删除按钮
    await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
    await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })
    await page.getByRole('button', { name: '任务记录' }).click()
    await expect(page.getByTestId('hmi-history-page')).toBeVisible({ timeout: 10_000 })

    // 确认不包含「再次执行」和「清理记录」按钮
    await expect(page.getByRole('button', { name: '再次执行' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: '清理记录' })).toHaveCount(0)

    // 展开成功卡片：看到步骤明细与上下文
    const okCard = page.locator('.card', { hasText: okFlowName }).first()
    await expect(okCard).toBeVisible({ timeout: 10_000 })
    await expect(okCard).toContainText('搬运取放')
    await okCard.click()
    await expect(okCard.getByTestId('hmi-history-detail')).toBeVisible()
    await expect(okCard.getByTestId('hmi-history-detail')).toContainText('步骤执行明细')

    // 检查取消卡片显示取消原因
    const cancelCard = page.locator('.card', { hasText: cancelFlowName }).first()
    await expect(cancelCard).toBeVisible()
    await expect(cancelCard).toContainText('人工取消')

    // 切换到「运行统计」Tab，验证日/周/月切换与 SVG 图表渲染
    await page.getByTestId('hmi-history-tab-stats').click()
    await expect(page.getByTestId('hmi-history-stats')).toBeVisible()
    await expect(page.getByTestId('hmi-history-stats')).toContainText('任务成功率')
    await expect(page.getByTestId('hmi-history-stats')).toContainText('按任务分类统计')
    await page.getByTestId('hmi-history-stats').getByRole('button', { name: '按周' }).click()
    await expect(page.getByTestId('hmi-history-stats')).toContainText('本周每日任务趋势')
    await page.getByTestId('hmi-history-stats').getByRole('button', { name: '按月' }).click()
    await expect(page.getByTestId('hmi-history-stats')).toContainText('本月每日任务趋势')

    // 4. 后台调试屏：一级导航进入「任务记录」
    await page.evaluate(() => {
      sessionStorage.clear()
      localStorage.clear()
    })
    await pairViaUI(page)
    const navLink = page.locator('.app-nav a', { hasText: '任务记录' })
    await expect(navLink).toBeVisible({ timeout: 10_000 })
    await navLink.click()
    await expect(page.getByTestId('web-history-page')).toBeVisible({ timeout: 10_000 })

    // 选中刚才跑通的搬运流程，验证右侧详情与持久化 Trace 快照
    const recRow = page.locator('.rec-item', { hasText: okFlowName }).first()
    await expect(recRow).toBeVisible({ timeout: 10_000 })
    await recRow.click()
    const detailPanel = page.getByTestId('web-history-detail')
    await expect(detailPanel).toContainText(okFlowName)
    await expect(detailPanel).toContainText('步骤执行明细与耗时占比')
    const tracePanel = page.getByTestId('web-history-trace-panel')
    await expect(tracePanel).toBeVisible()
    await expect(tracePanel.locator('.t-row').first()).toBeVisible({ timeout: 10_000 })

    // 切到「统计看板」：验证日/周/月与热力日历切换
    await page.getByTestId('web-history-tab-stats').click()
    const statsView = page.getByTestId('web-history-stats-view')
    await expect(statsView).toBeVisible()
    await expect(statsView).toContainText('按任务分类统计')
    await expect(statsView).toContainText('高频任务 Top 5')
    await statsView.getByRole('button', { name: '按月' }).click()
    await statsView.getByRole('button', { name: '热力日历' }).click()
    await expect(statsView.locator('.hm-grid')).toBeVisible()

    // 切回明细，验证单条删除 + 清理记录弹窗可打开
    await page.getByTestId('web-history-tab-list').click()
    await expect(page.getByTestId('web-history-cleanup-btn')).toBeVisible()
    await page.getByTestId('web-history-cleanup-btn').click()
    await expect(page.locator('.el-dialog', { hasText: '清理任务记录' })).toBeVisible()
    await page.locator('.el-dialog').getByRole('button', { name: '取消' }).click()

    // 删除本次用例产生的 2 条测试记录（验证删除 API & 保持数据整洁）
    const listRes = await (await request.get(`/api/history?q=${tag}`, { headers: authHeaders })).json()
    for (const item of listRes.items || []) {
      const del = await request.delete(`/api/history/${encodeURIComponent(item.runId)}`, { headers: authHeaders })
      expect(del.ok()).toBeTruthy()
    }
  } finally {
    await request.delete(`/api/flows/${okFlowId}`, { headers: authHeaders }).catch(() => {})
    await request.delete(`/api/flows/${cancelFlowId}`, { headers: authHeaders }).catch(() => {})
  }
})
