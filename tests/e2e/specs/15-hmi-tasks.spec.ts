import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例15：快速下发与自定义任务', async ({ page, request }) => {
  test.setTimeout(120_000)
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
  await page.getByRole('textbox').fill('屏上演示')
  await page.getByRole('button', { name: '保存' }).click()
  await expect(page.getByText('屏上演示')).toBeVisible()

  await page.locator('.card', { hasText: '屏上演示' }).getByRole('button', { name: '执行' }).click()
  await page.getByRole('button', { name: '确定' }).click()
  await expect(page.getByTestId('hmi-running')).toBeVisible()
  await page.getByRole('button', { name: '取消' }).click()
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })
  await page.getByRole('button', { name: '任务记录' }).click()
  await expect(page.getByText('屏上演示')).toBeVisible()
})
