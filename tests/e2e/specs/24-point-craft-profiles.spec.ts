import { expect, test } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例24：地图编辑器点位取/放货工艺配置、校验、旁路持久化与原地图零侵入', async ({ page, request }) => {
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

  const origProfResp = await request.get('/api/hmi/maps/zone-b.json/point-profiles', { headers: authHeaders })
  expect(origProfResp.ok()).toBeTruthy()
  const origProfiles = (await origProfResp.json()).points || {}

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

    // 1. 画两个路径点（采用与用例21一致的安全空白区域坐标），分别作为前置点与库位点
    await page.getByTestId('tool-add-menu').click()
    await page.getByTestId('add-PathPoint').click()
    const ptPre = { x: box.x + box.width * 0.28, y: box.y + box.height * 0.25 }
    const ptTarget = { x: box.x + box.width * 0.48, y: box.y + box.height * 0.25 }
    await page.mouse.click(ptPre.x, ptPre.y)
    await page.mouse.click(ptTarget.x, ptTarget.y)
    await page.getByTestId('place-done').click()

    // 选中第一个点命名为 craft_pre，并配置纯别名（不开取/放货也能单独保存别名）
    await page.mouse.click(ptPre.x, ptPre.y)
    await expect(page.getByTestId('property-panel')).toBeVisible({ timeout: 5_000 })
    await page.getByTestId('prop-name').fill('craft_pre')
    await page.getByTestId('prop-point-aliases').fill('四号位前置')
    await page.getByTestId('prop-apply').click()
    await page.locator('.drawer .icon-close').click()
    await expect(page.getByTestId('property-panel')).toBeHidden()
    // 等待画布 ResizeObserver 完成回位后再点击第二个点
    await page.waitForTimeout(200)

    // 选中第二个点命名为 craft_p4，配置别名 + 盲叉取货 + 放货工艺
    await page.mouse.click(ptTarget.x, ptTarget.y)
    await expect(page.getByTestId('property-panel')).toBeVisible({ timeout: 5_000 })
    await page.getByTestId('prop-name').fill('craft_p4')

    await expect(page.getByTestId('point-craft-section')).toBeVisible()
    // 校验：与其他点位别名冲突时阻止提交
    await page.getByTestId('prop-point-aliases').fill('四号位前置')
    await page.getByTestId('prop-apply').click()
    await expect(page.getByTestId('prop-craft-error')).toContainText('冲突')
    await page.getByTestId('prop-point-aliases').fill('叉车区四号库位点，四号库位')

    await page.getByTestId('prop-pick-enabled').check()
    // 连续画点自动连线后，应按路网自动填入唯一上游点 craft_pre，且伸出距离默认预填为车型标定最大值 640
    await expect(page.getByTestId('prop-pick-approach')).toHaveValue('craft_pre')
    await expect(page.getByTestId('prop-pick-approach-hint')).toContainText('craft_pre')
    await expect(page.getByTestId('prop-pick-extend-pos')).toHaveValue('640')

    // 校验：手动清空前置点时应阻止提交并报错（盲叉/栈板识别均必填前置点）
    await page.getByTestId('prop-pick-mode').selectOption('blind')
    await page.getByTestId('prop-pick-approach').selectOption('')
    await page.getByTestId('prop-pick-entry-height').fill('95')
    await page.getByTestId('prop-pick-post-lift-height').fill('180')
    await page.getByTestId('prop-apply').click()
    await expect(page.getByTestId('prop-craft-error')).toContainText('前置点')

    // 重新选中前置点，并开启放货工艺（自动填入 craft_pre 与默认最大伸出距离 640 + 必填放货前对位高度/放货高度）
    await page.getByTestId('prop-pick-approach').selectOption('craft_pre')
    await page.getByTestId('prop-place-enabled').check()
    await expect(page.getByTestId('prop-place-approach')).toHaveValue('craft_pre')
    await expect(page.getByTestId('prop-place-extend-pos')).toHaveValue('640')
    await page.getByTestId('prop-place-pre-drop-height').fill('180')
    await page.getByTestId('prop-place-drop-height').fill('95')
    await page.getByTestId('prop-apply').click()
    await expect(page.getByTestId('prop-craft-error')).toBeHidden()
    await expect(page.getByTestId('editor-slot-count')).toContainText('库位 1')

    // 2. 保存地图与点位工艺旁路配置
    await page.getByTestId('save-button').click()
    await expect(page.getByTestId('save-state')).toHaveText('已保存', { timeout: 10_000 })

    // 3. 校验旁路 API 落盘内容
    const savedProfResp = await request.get('/api/hmi/maps/zone-b.json/point-profiles', { headers: authHeaders })
    expect(savedProfResp.ok()).toBeTruthy()
    const savedProf = (await savedProfResp.json()).points
    expect(savedProf.craft_pre?.aliases).toEqual(['四号位前置'])
    expect(savedProf.craft_p4?.aliases).toEqual(['叉车区四号库位点', '四号库位'])
    expect(savedProf.craft_p4?.pick).toEqual({
      enabled: true,
      mode: 'blind',
      approach_point: 'craft_pre',
      observe_height: null,
      entry_height: 95,
      extend_pos: 640,
      post_lift_height: 180
    })
    expect(savedProf.craft_p4?.place).toEqual({
      enabled: true,
      approach_point: 'craft_pre',
      pre_drop_height: 180,
      extend_pos: 640,
      drop_height: 95
    })

    // 4. 校验车端原地图 JSON 中的 PathPoint 零侵入（不含 pick/place 私有字段）
    const savedMapData = (await (await request.get('/api/hmi/maps/zone-b.json', { headers: authHeaders })).json()).data
    const p4Raw = (savedMapData?.Objs?.PathPoint || []).find((p: any) => p.name === 'craft_p4')
    expect(p4Raw).toBeTruthy()
    expect(p4Raw.pick).toBeUndefined()
    expect(p4Raw.place).toBeUndefined()
  } finally {
    await request.put('/api/hmi/maps/zone-b.json', {
      headers: authHeaders,
      data: { data: origZoneB, reload: false }
    })
    await request.put('/api/hmi/maps/zone-b.json/point-profiles', {
      headers: authHeaders,
      data: { points: origProfiles }
    })
  }
})
