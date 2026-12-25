import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, resetSetupViaKiosk } from '../helpers'

test('用例7：开机后进入配对，车载屏显示二维码', async ({ page, request }) => {
  await ensureSetupCompleted(request)
  await page.goto('/')
  await expect(page.getByRole('button', { name: '显示/刷新配对码' })).toBeVisible()

  await resetSetupViaKiosk(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByRole('img', { name: '接入二维码' })).toBeVisible({ timeout: 15000 })
  await expect(page.getByRole('button', { name: '在本屏继续' })).toBeVisible()

  const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token') || '')
  const ticket = await request.get('/api/pair/join-ticket', {
    headers: { Authorization: `Bearer ${token}` }
  })
  expect(ticket.ok()).toBeTruthy()
  const joined = await request.post('/api/pair/join', { data: { ticket: (await ticket.json()).ticket } })
  expect(joined.ok()).toBeTruthy()
  await expect(page.getByText('手机已接入')).toBeVisible({ timeout: 8000 })
})

test.describe('品牌开场策略', () => {
  test.use({ contextOptions: { reducedMotion: 'no-preference' } })

  test('后台调试屏仅首次进入播放开场动画，再次进入跳过；车载屏永不播放', async ({ page, request }) => {
    await ensureSetupCompleted(request)

    // 1. 后台调试屏首次进入（localStorage 清空）：播放品牌开场
    await page.goto('/')
    await expect(page.getByTestId('boot-intro')).toBeVisible()
    // 等待开场播完进入配对页后，localStorage 应已记录已播标志
    await expect(page.getByRole('button', { name: '显示/刷新配对码' })).toBeVisible({ timeout: 15000 })
    const seen = await page.evaluate(() => window.localStorage.getItem('forkai_intro_seen'))
    expect(seen).toBe('1')

    // 2. 后台调试屏再次刷新：不再播放开场动画，直接进入
    await page.reload()
    await expect(page.getByTestId('boot-intro')).toHaveCount(0)
    await expect(page.getByRole('button', { name: '显示/刷新配对码' })).toBeVisible({ timeout: 10000 })

    // 3. 即使清空 localStorage，车载屏进入也绝不播放开场动画
    await page.evaluate(() => window.localStorage.removeItem('forkai_intro_seen'))
    await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
    await expect(page.getByTestId('boot-intro')).toHaveCount(0)
    await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 15000 })
  })
})

test('jarvis 尚未启动时：车载屏秒进并透出直连驱动故障与电量，后台调试屏停在自检页等待', async ({ page, request }) => {
  await ensureSetupCompleted(request)

  const mockDirectDriver = {
    connected: true,
    source: 'ros_direct',
    system_status: 'Lift driver overcurrent',
    system_error_code: 0x0102,
    battery: 68,
    fault_system: 0,
    fault_driver: 0,
    active_faults: [
      {
        code: '0x0102',
        source: 'driver',
        level: 2,
        detail: 'Lift driver overcurrent',
        ts: '2026-12-22 16:15:00'
      }
    ],
    ts: Date.now()
  }

  let selfcheckCalls = 0
  // 模拟 jarvis-g 尚未启动（前 2 次 selfcheck 返回 jarvis=false，/api/state 502，/ws/high & /ws/low 阻断）
  await page.route('**/api/console/selfcheck', async (route) => {
    selfcheckCalls += 1
    if (selfcheckCalls <= 2) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          ok: false,
          core: { ok: true },
          jarvis: { ok: false, error: 'All connection attempts failed' },
          rosbridge: { ok: true, detail: '二期接入' },
          directDriver: mockDirectDriver
        })
      })
      return
    }
    await route.continue()
  })
  await page.route('**/api/state', async (route) => {
    await route.fulfill({ status: 502, contentType: 'application/json', body: '{"error":"jarvis unreachable"}' })
  })
  await page.route('**/api/console/status', async (route) => {
    const resp = await route.fetch()
    const body = await resp.json()
    body.directDriver = mockDirectDriver
    await route.fulfill({ status: resp.status(), contentType: 'application/json', body: JSON.stringify(body) })
  })
  await page.routeWebSocket(/\/ws\/(high|low)/, (ws) => {
    ws.close()
  })

  // 1. 后台调试屏（PC/手机）停在自检页等待 jarvis-g，且能看到底层驱动直连故障与电量，重试通过后自动进入
  await page.goto('/')
  await expect(page.getByText('[WAIT] jarvis 等待启动...')).toBeVisible({ timeout: 5000 })
  await expect(page.getByText('等待启动...', { exact: true })).toBeVisible()
  await expect(page.getByTestId('boot-card')).toContainText('0x0102')
  await expect(page.getByTestId('boot-card')).toContainText('68%')
  await expect(page.getByTestId('boot-card')).not.toContainText('rosbridge')
  await expect(page.getByTestId('boot-card')).toHaveCount(0, { timeout: 15000 })
  expect(selfcheckCalls).toBeGreaterThanOrEqual(3)

  // 2. 车载屏直接秒进首页，不卡在 boot-card，且展示直连驱动故障与电量
  selfcheckCalls = 0
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 10000 })
  await expect(page.getByTestId('hmi-status-bar')).toContainText('主控启动中')
  await expect(page.getByTestId('hmi-status-bar')).toContainText('68%')
  await expect(page.getByTestId('hmi-statusbar-faults')).toContainText('故障 1')
  await expect(page.getByTestId('hmi-home-alarm')).toContainText('0x0102')
  await expect(page.getByTestId('hmi-home-coaching')).toContainText('底层驱动直连')

  // 点击故障胶囊打开抽屉，核验底层驱动直连故障详情可见
  await page.getByTestId('hmi-statusbar-faults').click()
  await expect(page.getByTestId('hmi-fault-drawer')).toContainText('0x0102')
  await expect(page.getByTestId('hmi-fault-drawer')).toContainText('Lift driver overcurrent')
})
