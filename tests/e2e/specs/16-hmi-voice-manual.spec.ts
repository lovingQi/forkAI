import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例16：语音浮层与手动操作', async ({ page, request }) => {
  test.setTimeout(90_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })

  await page.getByRole('button', { name: '麦克风' }).click()
  const talk = page.getByRole('button', { name: '按住说话' })
  await expect(talk).toBeVisible()
  const box = await talk.boundingBox()
  if (!box) throw new Error('按住说话不可见')
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  await page.waitForTimeout(1500)
  await page.mouse.up()
  await expect(page.getByTestId('hmi-voice').getByText('识别中')).toBeVisible()
  await page.getByRole('button', { name: '关闭' }).click()
  await expect(page.getByTestId('hmi-voice')).toBeHidden()

  await page.getByRole('button', { name: '手动操作' }).click()
  const take = page.getByRole('button', { name: '获取控制权' })
  const forward = page.getByRole('button', { name: '前进', exact: true })
  await expect(take.or(forward)).toBeVisible()
  if (await take.isVisible()) {
    await take.click()
    await expect(forward).toBeVisible()
  }
  const pad = await forward.boundingBox()
  if (!pad) throw new Error('前进不可见')
  const drive = page.waitForRequest((req) => req.method() === 'POST' && req.url().includes('/api/console/drive') && !req.url().includes('stop'))
  await page.mouse.move(pad.x + pad.width / 2, pad.y + pad.height / 2)
  await page.mouse.down()
  await drive
  await page.mouse.up()

  const stopped = page.waitForRequest((req) => req.method() === 'POST' && req.url().includes('/api/console/drive/stop'))
  await page.getByRole('button', { name: '手动操作' }).click()
  await stopped
})
