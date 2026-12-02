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

  // 四向避障透传、并发优先级与老车端缺省降级（无需刷新页面）
  try {
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'front', omitTruckState: false }
    })
    await expect(page.getByTestId('hmi-home-state')).toContainText('前向避障')
    await expect(page.getByTestId('hmi-home-alarm')).toContainText('前向避障')
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('车头前方有障碍物')

    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'back', omitTruckState: false }
    })
    await expect(page.getByTestId('hmi-home-state')).toContainText('后向避障')
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('货叉后方有障碍物')

    // lost 与 front 并发：定位丢失优先级高于避障，全屏口径一致
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'lost', truck_state: 'front', omitTruckState: false }
    })
    await expect(page.getByTestId('hmi-home-state')).toContainText('定位丢失')
    await expect(page.getByTestId('hmi-home-alarm')).toContainText('定位丢失')
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('定位已丢失')

    // 老车端缺省 truck_state 时必须清除残留 front，降级为整车避障受阻
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'stuck', truck_state: 'none', omitTruckState: true }
    })
    await expect(page.getByTestId('hmi-home-state')).toContainText('避障受阻')
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('检测到周边障碍物')

    // 老车端恢复正常（仍缺省 truck_state）时彻底清空告警
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'none', omitTruckState: true }
    })
    await expect(page.getByTestId('hmi-home-alarm')).toContainText('正常')
    await expect(page.getByTestId('hmi-home-coaching')).toHaveCount(0)
  } finally {
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'none', omitTruckState: false }
    })
  }
})
