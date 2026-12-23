import { expect, test } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例21：地图编辑器画点（连续+自动连线）、连线/弯道编辑、拖框/多边形画安全区', async ({ page, request }) => {
  test.setTimeout(120_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })

  const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
  const authHeaders = { Authorization: `Bearer ${token}` }

  const origResp = await request.get('/api/hmi/maps/zone-b.json', { headers: authHeaders })
  expect(origResp.ok()).toBeTruthy()
  const origZoneB = (await origResp.json()).data

  try {
    await page.evaluate(() => {
      window.location.hash = '#/hmi/maps'
    })
    const known = page.getByRole('button', { name: '我知道了' })
    if (await known.waitFor({ state: 'visible', timeout: 2500 }).then(() => true).catch(() => false)) {
      await known.click()
    }
    const zoneBCard = page.locator('[data-testid="vehicle-map-card"][data-map-name="zone-b.json"]')
    await expect(zoneBCard).toBeVisible({ timeout: 10_000 })
    await zoneBCard.getByTestId('map-edit-btn').click()
    await expect(page.getByTestId('map-editor')).toBeVisible({ timeout: 10_000 })

    const canvas = page.locator('canvas.editor-canvas')
    const box = (await canvas.boundingBox())!
    expect(box).toBeTruthy()

    // 1. 连续画点 + 自动连线：进入画点模式后连续点 3 下，不退出模式也不强弹属性抽屉
    await page.getByTestId('tool-add-menu').click()
    await expect(page.getByTestId('add-panel')).toBeVisible()
    await page.getByTestId('add-PathPoint').click()
    await expect(page.getByTestId('place-continuous-toggle')).toHaveClass(/on/)
    await expect(page.getByTestId('place-autolink-toggle')).toHaveClass(/on/)

    const pt1 = { x: box.x + box.width * 0.28, y: box.y + box.height * 0.25 }
    const pt2 = { x: box.x + box.width * 0.48, y: box.y + box.height * 0.25 }
    const pt3 = { x: box.x + box.width * 0.48, y: box.y + box.height * 0.42 }

    await page.mouse.click(pt1.x, pt1.y)
    await expect(page.getByTestId('property-panel')).toBeHidden()
    await page.mouse.click(pt2.x, pt2.y)
    await page.mouse.click(pt3.x, pt3.y)
    await expect(page.getByTestId('place-done')).toBeVisible()
    await page.getByTestId('place-done').click()

    // 2. 直接点选画布上的自动连线 -> 打开连线属性抽屉 -> 转为贝塞尔弯道
    const mid12 = { x: (pt1.x + pt2.x) / 2, y: (pt1.y + pt2.y) / 2 }
    await page.mouse.click(mid12.x, mid12.y)
    await expect(page.getByTestId('edge-property-panel')).toBeVisible({ timeout: 5_000 })
    await page.getByTestId('edge-type-bezier').click()
    await expect(page.getByTestId('edge-reset-curve')).toBeVisible()

    // 关闭连线属性抽屉
    await page.locator('.drawer .icon-close').click()
    await expect(page.getByTestId('edge-property-panel')).toBeHidden()

    // 3. 画区域：拖框画「限速区（VelLimitArea）」
    await page.getByTestId('tool-area').click()
    await expect(page.getByTestId('area-panel')).toBeVisible()
    await page.getByTestId('add-VelLimitArea').click()

    const r1 = { x: box.x + box.width * 0.62, y: box.y + box.height * 0.22 }
    const r2 = { x: box.x + box.width * 0.78, y: box.y + box.height * 0.36 }
    await page.mouse.move(r1.x, r1.y)
    await page.mouse.down()
    await page.mouse.move(r2.x, r2.y, { steps: 6 })
    await page.mouse.up()

    // 4. 画多边形「禁行区（ForbiddenArea）」
    await page.getByTestId('tool-area').click()
    await page.getByTestId('add-ForbiddenArea').click()
    await page.getByTestId('area-shape-polygon').click()
    await page.mouse.click(box.x + box.width * 0.22, box.y + box.height * 0.65)
    await page.mouse.click(box.x + box.width * 0.34, box.y + box.height * 0.65)
    await page.mouse.click(box.x + box.width * 0.30, box.y + box.height * 0.78)
    await expect(page.getByTestId('area-poly-finish')).toBeVisible()
    await page.getByTestId('area-poly-finish').click()
    await page.getByTestId('area-done').click()

    // 5. 点击新建的限速区（轻点选中，验证尺寸摘要与限速值可修改）
    const rectCenter = { x: (r1.x + r2.x) / 2, y: (r1.y + r2.y) / 2 }
    await page.mouse.click(rectCenter.x, rectCenter.y)
    await expect(page.getByTestId('property-panel')).toBeVisible({ timeout: 5_000 })
    await expect(page.getByTestId('prop-size-summary')).toBeVisible()
    await page.getByTestId('prop-vel').fill('400')
    await page.getByTestId('prop-apply').click()

    // 6. 保存地图并校验后端落盘 UMCL 数据结构
    await page.getByTestId('save-button').click()
    await expect(page.getByTestId('save-state')).toHaveText('已保存', { timeout: 10_000 })

    const savedData = (await (await request.get('/api/hmi/maps/zone-b.json', { headers: authHeaders })).json()).data
    const pathPts = savedData?.Objs?.PathPoint || []
    const origPathCount = (origZoneB?.Objs?.PathPoint || []).length
    expect(pathPts.length).toBe(origPathCount + 3)

    // 至少有一条路径点含贝塞尔弯道（type===1 且 bezier 非空）
    const hasBezier = pathPts.some(
      (p: any) =>
        typeof p.bezier === 'string' &&
        p.bezier.trim().length > 0 &&
        (p.connections || []).some((c: any) => Number(c.type) === 1)
    )
    expect(hasBezier).toBe(true)

    // 限速区已新增且速度为 400
    const velAreas = savedData?.Objs?.VelLimitArea || []
    expect(velAreas.some((a: any) => Number(a.vel) === 400)).toBe(true)

    // 多边形禁行区已新增（>= 6 个数值，即 >= 3 个顶点）
    const forbidAreas = savedData?.Objs?.ForbiddenArea || []
    expect(forbidAreas.length).toBeGreaterThanOrEqual(1)
    const polyNums = String(forbidAreas[0].points || '').trim().split(/\s+/).filter(Boolean)
    expect(polyNums.length).toBeGreaterThanOrEqual(6)

    // 原有避障区保留
    expect((savedData?.Objs?.AvoidArea || []).length).toBeGreaterThanOrEqual(1)
  } finally {
    if (origZoneB) {
      await request.put('/api/hmi/maps/zone-b.json', {
        headers: authHeaders,
        data: { data: origZoneB, reload: false }
      })
    }
  }
})
