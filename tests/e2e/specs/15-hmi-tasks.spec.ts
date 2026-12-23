import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例15：快速下发与自定义任务', async ({ page, request }) => {
  test.setTimeout(120_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })

  await page.getByRole('button', { name: '快速下发' }).click()
  await page.getByRole('button', { name: 'p1', exact: true }).click()
  await page.getByRole('button', { name: '立即执行' }).click()
  await page.getByRole('button', { name: '确定' }).click()
  await expect(page.getByTestId('hmi-running')).toBeVisible()
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 30_000 })

  await page.getByRole('button', { name: '自定义任务' }).click()
  await expect(page.getByTestId('hmi-task-editor')).toBeVisible()
  await page.locator('.palette').getByRole('button', { name: '前往点位' }).click()
  await expect(page.locator('.task-node')).toHaveCount(1)

  // 画布有未保存改动时点左上角返回：确认弹窗不得被 hashchange 闪关，可选择留在当前或放弃改动返回首页
  await page.locator('.back-btn').click()
  await expect(page.locator('.el-message-box', { hasText: '未保存提醒' })).toBeVisible()
  await page.locator('.el-message-box').getByRole('button', { name: '留在当前' }).click()
  await expect(page.getByTestId('hmi-task-editor')).toBeVisible()
  await expect(page.locator('.task-node')).toHaveCount(1)

  await page.locator('.back-btn').click()
  await expect(page.locator('.el-message-box', { hasText: '未保存提醒' })).toBeVisible()
  await page.locator('.el-message-box').getByRole('button', { name: '放弃改动' }).click()
  await expect(page.getByTestId('hmi-home')).toBeVisible()

  await page.getByRole('button', { name: '自定义任务' }).click()
  await expect(page.getByTestId('hmi-task-editor')).toBeVisible()
  await page.locator('.palette').getByRole('button', { name: '前往点位' }).click()
  await page.locator('.node-panel .el-form-item', { hasText: 'goal_name' }).locator('input').first().fill('p1')
  await page.locator('.palette').getByRole('button', { name: '前往点位' }).click()
  await page.locator('.node-panel .el-form-item', { hasText: 'goal_name' }).locator('input').first().fill('p2')
  await expect(page.locator('.task-node')).toHaveCount(2)
  await expect(page.locator('.vue-flow__edge')).toHaveCount(1)
  const taskName = `屏上演示${Date.now() % 100000}`
  await page.getByPlaceholder('流程名（支持中文）').fill(taskName)
  await page.locator('.topbar').getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.locator('.el-message--success', { hasText: '已保存' })).toBeVisible()

  // 返回首页 -> 进入任务清单 -> 执行刚才保存的任务流
  await page.locator('.back-btn').click()
  await expect(page.getByTestId('hmi-home')).toBeVisible()
  await page.getByRole('button', { name: '任务清单' }).click()
  await expect(page.getByRole('heading', { name: taskName })).toBeVisible()

  await page.locator('.card', { hasText: taskName }).getByRole('button', { name: '执行' }).click()
  await page.getByRole('button', { name: '确定' }).click()
  await expect(page.getByTestId('hmi-running')).toBeVisible()

  // 任务执行中触发四向避障：原地切为双栏警示态，障碍解除后切回简洁大字
  try {
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'front', omitTruckState: false }
    })
    await expect(page.getByTestId('hmi-running-alert')).toBeVisible({ timeout: 8_000 })
    await expect(page.getByTestId('hmi-running-alert')).toContainText('前向避障')
    await expect(page.getByTestId('hmi-running-alert')).toContainText('车头前方有障碍物')

    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'back', omitTruckState: false }
    })
    await expect(page.getByTestId('hmi-running-alert')).toContainText('后向避障')
    await expect(page.getByTestId('hmi-running-alert')).toContainText('货叉后方有障碍物')

    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'none', omitTruckState: false }
    })
    await expect(page.getByTestId('hmi-running-alert')).toBeHidden({ timeout: 8_000 })
    await expect(page.getByTestId('hmi-running')).toBeVisible()
  } finally {
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'none', omitTruckState: false }
    })
  }

  const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
  const cancelled = await request.post('/api/flow-engine/cancel', {
    headers: { Authorization: `Bearer ${token}` }
  })
  expect(cancelled.ok()).toBeTruthy()
  await expect(page.getByTestId('hmi-running')).toBeHidden()
  await expect(page.getByRole('button', { name: '任务记录' })).toBeVisible({ timeout: 20_000 })
  await page.getByRole('button', { name: '任务记录' }).click()
  await expect(page.getByRole('heading', { name: taskName })).toBeVisible()
})

test('用例15b：车端充电中切充电展示并可返回首页', async ({ page, request }) => {
  test.setTimeout(60_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })

  try {
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { charing: true, battery: 74 }
    })
    await expect(page.getByTestId('hmi-charging')).toBeVisible({ timeout: 8_000 })
    await expect(page.getByTestId('hmi-charging')).toContainText('正在充电')
    await expect(page.getByTestId('hmi-charging')).toContainText('74')
    await expect(page.getByTestId('hmi-running')).toBeVisible()
    await expect(page.getByTestId('hmi-charging-home')).toBeVisible()
    await page.getByTestId('hmi-charging-home').click()
    await expect(page.getByTestId('hmi-charging')).toBeHidden()
    await expect(page.getByTestId('hmi-home')).toBeVisible()
    await expect(page.getByTestId('hmi-home')).toContainText('充电中')

    // 先结束充电态，再开任务，随后注入 charing，覆盖「充电任务仍在跑」时的返回首页
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { charing: false }
    })
    await expect(page.getByTestId('hmi-home')).toBeVisible()

    await page.getByRole('button', { name: '快速下发' }).click()
    await page.getByRole('button', { name: 'p1', exact: true }).click()
    await page.getByRole('button', { name: '立即执行' }).click()
    await page.getByRole('button', { name: '确定' }).click()
    await expect(page.getByTestId('hmi-running')).toBeVisible()
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { charing: true, battery: 83 }
    })
    await expect(page.getByTestId('hmi-charging')).toBeVisible({ timeout: 8_000 })
    await expect(page.getByTestId('hmi-charging-home')).toBeVisible()
    await page.getByTestId('hmi-charging-home').click()
    await expect(page.getByTestId('hmi-charging')).toBeHidden()
    await expect(page.getByTestId('hmi-home')).toBeVisible()
    const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
    await request.post('/api/flow-engine/cancel', {
      headers: { Authorization: `Bearer ${token}` }
    })
  } finally {
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { charing: false }
    })
  }
})
