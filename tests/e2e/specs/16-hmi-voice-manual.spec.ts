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

test('用例16b：车载屏播放 cabin 通道 target=vehicle 播报，远端后台不串播', async ({ browser, request }) => {
  test.setTimeout(60_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)

  // 1) 打开车载屏 Kiosk
  const kioskCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } })
  const kioskPage = await kioskCtx.newPage()
  const kioskLogs: string[] = []
  kioskPage.on('console', (msg) => kioskLogs.push(msg.text()))
  await kioskPage.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(kioskPage.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })

  // 2) 打开一个远端控制台页面（非 Kiosk）
  const remoteCtx = await browser.newContext({ viewport: { width: 1280, height: 800 } })
  const remotePage = await remoteCtx.newPage()
  const remoteLogs: string[] = []
  remotePage.on('console', (msg) => remoteLogs.push(msg.text()))
  const pairStart = await (await request.post('/api/pair/start')).json()
  const pairConf = await (await request.post('/api/pair/confirm', { data: { code: pairStart.code } })).json()
  await remotePage.addInitScript(
    ({ token, cid }) => {
      localStorage.setItem('forkai_pair_token', token)
      localStorage.setItem('forkai_client_id', cid)
      sessionStorage.removeItem('forkai_is_kiosk')
    },
    { token: pairConf.pairToken, cid: 'remote-test-client' }
  )
  await remotePage.goto('/#/')
  await remotePage.waitForTimeout(1000)

  // 3) 通过 cabin 通道发「停止」（规则直达不依赖云端 LLM，resolve_target("cabin","move")="vehicle"）
  const res = await request.post('/api/voice/text', {
    headers: { Authorization: `Bearer ${pairConf.pairToken}` },
    data: { text: '停止', channel: 'cabin' }
  })
  expect(res.ok()).toBeTruthy()
  const body = await res.json()
  expect(body.target).toBe('vehicle')
  expect(body.utterance).toBe('已停止')

  await expect
    .poll(() => kioskLogs.some((l) => l.includes('target=vehicle') && l.includes('kiosk=true') && l.includes('已停止')), {
      timeout: 5000
    })
    .toBe(true)

  // 远端非 Kiosk 不应播报 target=vehicle
  await remotePage.waitForTimeout(400)
  expect(remoteLogs.some((l) => l.includes('target=vehicle'))).toBe(false)

  await kioskCtx.close()
  await remoteCtx.close()
})
