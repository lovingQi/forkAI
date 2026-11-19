import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例18：车载屏地图触屏', async ({ page, request }) => {
  test.setTimeout(120_000)
  const status = await request.get('http://127.0.0.1:19010/api/v1/mapping/status').catch(() => null)
  test.skip(!status?.ok(), '建图演示服务未启动')
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })
  await page.evaluate(() => {
    window.location.hash = '#/hmi/maps'
  })
  const known = page.getByRole('button', { name: '我知道了' })
  const showed = await known.waitFor({ state: 'visible', timeout: 3000 }).then(() => true).catch(() => false)
  if (showed) await known.click()

  const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
  await request.post('/api/site/unlock', {
    headers: { Authorization: `Bearer ${token}` },
    data: { local: true, force: true }
  })
  const online = page.getByRole('button', { name: '在线建图' })
  if (await online.isEnabled()) {
    await online.click()
    await page.getByRole('button', { name: '重新检查' }).click()
    await expect(page.getByText('已就绪')).toBeVisible({ timeout: 15000 })
    await page.getByRole('button', { name: '开始建图' }).click()
    await expect(page.getByText('建图中')).toBeVisible({ timeout: 15000 })
    await page.getByRole('button', { name: '取消建图' }).click()
    await page.getByRole('button', { name: '确定' }).click()
    await expect(online).toBeVisible({ timeout: 10000 })
  }

  await page.locator('li').filter({ has: page.locator('span', { hasText: /^编辑器验收地图$/ }) }).getByRole('button', { name: '编辑' }).click()
  const editor = page.getByTestId('map-editor')
  await expect(editor).toBeVisible()
  const before = await editor.getAttribute('data-scale')
  await page.getByTestId('tool-zoom-in').click()
  await expect.poll(async () => editor.getAttribute('data-scale')).not.toBe(before)
  await page.getByTestId('editor-back').click()
  await expect(page.getByRole('heading', { name: '已保存的地图' })).toBeVisible()
})
