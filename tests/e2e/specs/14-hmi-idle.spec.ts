import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例14：待机眨眼，按住不退出，轻触退出', async ({ page, request }) => {
  test.setTimeout(90_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })
  const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
  const headers = { Authorization: `Bearer ${token}` }
  const put = await request.put('/api/hmi/settings', { headers, data: { idleSeconds: 5 } })
  expect(put.ok(), await put.text()).toBeTruthy()
  await page.reload()
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })
  await expect(page.getByTestId('hmi-idle')).toBeVisible({ timeout: 12_000 })

  await page.mouse.move(640, 400)
  await page.mouse.down()
  await page.waitForTimeout(400)
  await page.mouse.up()
  await expect(page.getByTestId('hmi-idle')).toBeVisible()

  await page.mouse.click(640, 400)
  await expect(page.getByTestId('hmi-idle')).toBeHidden()
  await expect(page).toHaveURL(/#\/hmi\/?$/)

  await request.put('/api/hmi/settings', { headers, data: { idleSeconds: 60 } })
})
