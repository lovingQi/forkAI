import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例13：车载屏外壳与急停横幅', async ({ page, request }) => {
  test.setTimeout(90_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })
  await expect(page.getByTestId('hmi-status-bar')).toBeVisible()
  await expect(page.getByRole('button', { name: '急停' })).toHaveCount(0)

  await request.post('http://127.0.0.1:8080/api/debug/state', { data: { alarm: 'estop' } })
  await expect(page.getByTestId('hmi-estop-banner')).toBeVisible()
  await request.post('http://127.0.0.1:8080/api/debug/state', { data: { alarm: 'normal' } })
  await expect(page.getByTestId('hmi-estop-banner')).toBeHidden()
})
