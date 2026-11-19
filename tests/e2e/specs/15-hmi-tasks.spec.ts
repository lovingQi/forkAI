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
  await page.getByRole('button', { name: '加一步' }).click()
  await page.getByRole('button', { name: 'p1', exact: true }).click()
  await page.getByRole('button', { name: '加一步' }).click()
  await page.locator('.step').nth(1).getByRole('button', { name: 'p2', exact: true }).click()
  const taskName = `屏上演示${Date.now() % 100000}`
  await page.getByRole('textbox').fill(taskName)
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByRole('heading', { name: taskName })).toBeVisible()

  await page.locator('.card', { hasText: taskName }).getByRole('button', { name: '执行' }).click()
  await page.getByRole('button', { name: '确定' }).click()
  await expect(page.getByTestId('hmi-running')).toBeVisible()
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
