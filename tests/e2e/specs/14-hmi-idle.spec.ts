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
  try {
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

    // 再次进入待机后，触发避障（stuck）自动唤醒回首页展示方向告警
    await expect(page.getByTestId('hmi-idle')).toBeVisible({ timeout: 12_000 })
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'front', omitTruckState: false }
    })
    await expect(page.getByTestId('hmi-idle')).toBeHidden({ timeout: 8_000 })
    await expect(page.getByTestId('hmi-home-state')).toContainText('前向避障')

    // 恢复正常后再进入待机，触发定位丢失（lost）自动唤醒回首页
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'none', omitTruckState: false }
    })
    await expect(page.getByTestId('hmi-idle')).toBeVisible({ timeout: 12_000 })
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'lost', truck_state: 'none', omitTruckState: false }
    })
    await expect(page.getByTestId('hmi-idle')).toBeHidden({ timeout: 8_000 })
    await expect(page.getByTestId('hmi-home-state')).toContainText('定位丢失')
  } finally {
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'none', omitTruckState: false }
    })
    await request.put('/api/hmi/settings', { headers, data: { idleSeconds: 60 } })
  }
})
