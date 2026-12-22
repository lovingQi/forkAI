import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例18：车载屏车端地图管理、切换联动与触屏编辑', async ({ page, request }) => {
  test.setTimeout(150_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })

  const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
  const authHeaders = { Authorization: `Bearer ${token}` }

  // 备份原始 zone-b.json 并确保起点为 umcl-map3.json 生效
  const origMapsResp = await request.get('/api/hmi/maps', { headers: authHeaders })
  expect(origMapsResp.ok()).toBeTruthy()
  const origMapsBody = await origMapsResp.json()
  const origActive = 'umcl-map3.json'
  if (origMapsBody.configuredName !== origActive || origMapsBody.loadedName !== origActive) {
    await request.post(`/api/hmi/maps/${encodeURIComponent(origActive)}/activate`, { headers: authHeaders })
  }
  const origZoneBResp = await request.get('/api/hmi/maps/zone-b.json', { headers: authHeaders })
  const origZoneBData = origZoneBResp.ok() ? (await origZoneBResp.json()).data : null
  const origUmcl3Resp = await request.get('/api/hmi/maps/umcl-map3.json', { headers: authHeaders })
  const origUmcl3Data = origUmcl3Resp.ok() ? (await origUmcl3Resp.json()).data : null

  try {
    await page.evaluate(() => {
      window.location.hash = '#/hmi/maps'
    })
    const known = page.getByRole('button', { name: '我知道了' })
    const showed = await known.waitFor({ state: 'visible', timeout: 3000 }).then(() => true).catch(() => false)
    if (showed) await known.click()

    // 1. 车端地图缩略图列表可见，且正式地图无删除按钮
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 15_000 })
    const cards = page.getByTestId('vehicle-map-card')
    await expect(page.locator('[data-testid="vehicle-map-card"][data-map-name="umcl-map3.json"]')).toBeVisible({ timeout: 10_000 })
    await expect(page.locator('[data-testid="vehicle-map-card"][data-map-name="zone-b.json"]')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('configured-map-name')).toHaveText('umcl-map3.json')
    await expect(cards.first().locator('img.thumb-img')).toBeVisible({ timeout: 10_000 })
    await expect(cards.first().getByRole('button', { name: /删除/ })).toHaveCount(0)

    // 1b. 打开非当前地图（zone-b.json）编辑：验证禁用「按车位打点」与「车体叠加」，防止跨坐标系误标
    const zoneBCard = page.locator('[data-testid="vehicle-map-card"][data-map-name="zone-b.json"]')
    await zoneBCard.getByTestId('map-edit-btn').click()
    await expect(page.getByTestId('map-editor')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('mark-at-vehicle')).toBeDisabled()
    await expect(page.getByTestId('toggle-vehicle-overlay')).toBeDisabled()
    await page.getByTestId('editor-back').click()
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 10_000 })

    // 1c. 打开当前生效真车 UMCL3 地图（umcl-map3.json），测试点击点位弹出抽屉不引起画布缩放与漂移，且保存无损保留 costs/bezier/ext/安全区
    const umcl3Card = page.locator('[data-testid="vehicle-map-card"][data-map-name="umcl-map3.json"]')
    await umcl3Card.dblclick()
    await expect(page.getByTestId('map-editor')).toBeVisible({ timeout: 10_000 })
    const canvasEl = page.locator('canvas.editor-canvas')
    const boxBefore = await canvasEl.boundingBox()
    expect(boxBefore).toBeTruthy()
    await page.getByTestId('mark-at-vehicle').click()
    await page.getByTestId('mark-vehicle-name').fill('p_umcl3_tap')
    await page.getByTestId('mark-vehicle-confirm').click()
    await expect(page.getByTestId('property-panel')).toBeVisible({ timeout: 5_000 })
    const xMarked = await page.getByTestId('prop-x').inputValue()
    const yMarked = await page.getByTestId('prop-y').inputValue()

    // 保存 umcl-map3.json 并重载，使保存状态回到「已保存」
    await page.getByTestId('save-button').click()
    await expect(page.getByTestId('reload-prompt-modal')).toBeVisible({ timeout: 10_000 })
    await page.getByTestId('reload-prompt-confirm').click()
    await expect(page.getByTestId('reload-prompt-modal')).toBeHidden({ timeout: 10_000 })
    await expect(page.getByTestId('save-state')).toHaveText('已保存')

    // 居中并放大后关闭右侧抽屉，模拟触屏轻点（含 3px 抖动）选中 p_umcl3_tap：验证悬浮抽屉不挤占画布、坐标 0 漂移且不脏化
    await page.getByTestId('prop-locate').click()
    await page.getByTestId('tool-zoom-in').click()
    await page.getByTestId('tool-zoom-in').click()
    await page.getByTestId('tool-zoom-in').click()
    await page.locator('.drawer .icon-close').click()
    await expect(page.getByTestId('property-panel')).toBeHidden({ timeout: 5_000 })

    const boxClosed = await canvasEl.boundingBox()
    const cx = boxClosed!.x + boxClosed!.width / 2
    const cy = boxClosed!.y + boxClosed!.height / 2
    await page.mouse.move(cx, cy)
    await page.mouse.down()
    await page.mouse.move(cx + 3, cy + 2)
    await page.mouse.up()
    await expect(page.getByTestId('property-panel')).toBeVisible({ timeout: 5_000 })
    const boxWithDrawer = await canvasEl.boundingBox()
    expect(Math.abs((boxWithDrawer?.width || 0) - (boxClosed?.width || 0))).toBeLessThanOrEqual(2)
    // p1 与刚打的点同在 (-11696, -624)，首次单击命中 p1；坐标必须精确保持 -11696/-624 且不产生未保存脏态
    await expect(page.getByTestId('prop-name')).toHaveValue('p1')
    await expect(page.getByTestId('prop-x')).toHaveValue('-11696')
    await expect(page.getByTestId('prop-y')).toHaveValue('-624')
    await expect(page.getByTestId('save-state')).toHaveText('已保存')

    // 验证保存后的 umcl-map3.json 原生 UMCL3 结构无损
    const umcl3After = (await (await request.get('/api/hmi/maps/umcl-map3.json', { headers: authHeaders })).json()).data
    const p2After = (umcl3After?.Objs?.PathPoint || []).find((p: any) => p.name === 'p2')
    expect(Array.isArray(p2After?.costs)).toBe(true)
    expect(p2After?.bezier).toBe('-1936 0 -1936 0 0 0 0 0')
    expect(p2After?.connections?.[0]?.ext).toEqual({})
    expect(umcl3After?.Objs?.IOSheildArea).toEqual(origUmcl3Data?.Objs?.IOSheildArea)
    expect(umcl3After?.Objs?.LaserShrinkArea).toEqual(origUmcl3Data?.Objs?.LaserShrinkArea)
    await page.getByTestId('editor-back').click()
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 10_000 })

    // 检查 1280×800 无水平溢出
    const overflowX = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflowX).toBeLessThanOrEqual(2)

    // 2. 切换当前地图到 zone-b.json 并验证跨界面联动刷新（首页 + 本机信息 + 快捷任务小地图）
    await zoneBCard.getByTestId('map-activate-btn').click()
    await page.getByRole('button', { name: '确认切换' }).click()
    await expect(page.getByTestId('configured-map-name')).toHaveText('zone-b.json', { timeout: 10_000 })
    await expect(page.getByTestId('loaded-map-name')).toHaveText('zone-b.json', { timeout: 10_000 })
    await expect(page.getByTestId('map-status-banner')).toContainText('定位')

    // 验证首页「当前地图」通栏卡片同步刷新为 zone-b（去除 .json 后缀，title 保留原文件名）
    await page.evaluate(() => {
      window.location.hash = '#/hmi'
    })
    await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 10_000 })
    const homeMap = page.getByTestId('hmi-home-map')
    await expect(homeMap).toContainText('zone-b', { timeout: 10_000 })
    await expect(homeMap).toHaveAttribute('title', 'zone-b.json')

    // 验证快捷任务页 HmiMiniMap 与点位选择器同步更新为 zone-b.json 及其路径点 b1
    await page.evaluate(() => {
      window.location.hash = '#/hmi/quick'
    })
    await expect(page.locator('.minimap canvas.obs-layer').first()).toBeVisible({ timeout: 10_000 })
    await expect(page.locator('.minimap .map-title').first()).toContainText('zone-b.json', { timeout: 10_000 })
    await expect(page.getByRole('button', { name: 'b1', exact: true })).toBeVisible({ timeout: 10_000 })

    // 验证设置 -> 本机信息「当前地图」同步刷新为 zone-b.json
    await page.evaluate(() => {
      window.location.hash = '#/hmi/settings'
    })
    await page.getByRole('button', { name: '本机信息' }).click()
    await expect(page.getByText('zone-b.json')).toBeVisible({ timeout: 10_000 })

    // 3. 回到地图管理页，记录缩略图 URL，双击 zone-b.json 进入新版触屏编辑器
    await page.evaluate(() => {
      window.location.hash = '#/hmi/maps'
    })
    await expect(zoneBCard).toBeVisible({ timeout: 10_000 })
    const thumbBefore = await zoneBCard.locator('img.thumb-img').getAttribute('src')
    await zoneBCard.dblclick()

    const editor = page.getByTestId('map-editor')
    await expect(editor).toBeVisible({ timeout: 10_000 })
    const beforeScale = await editor.getAttribute('data-scale')
    await page.getByTestId('tool-zoom-in').click()
    await expect.poll(async () => editor.getAttribute('data-scale')).not.toBe(beforeScale)

    // 按当前车位打点 + 保存当前使用地图 + 触发重载提示确认
    await page.getByTestId('mark-at-vehicle').click()
    await expect(page.getByTestId('mark-vehicle-modal')).toBeVisible()
    await page.getByTestId('mark-vehicle-name').fill('p_e2e_mark')
    await page.getByTestId('mark-vehicle-confirm').click()
    await expect(page.getByTestId('save-state')).toHaveText('未保存')

    await page.getByTestId('save-button').click()
    await expect(page.getByTestId('reload-prompt-modal')).toBeVisible({ timeout: 10_000 })
    await page.getByTestId('reload-prompt-confirm').click()
    await expect(page.getByTestId('reload-prompt-modal')).toBeHidden({ timeout: 10_000 })
    await expect(page.getByTestId('save-state')).toHaveText('已保存')

    // 验证保存后车端实时地图包含新点且原有 AvoidArea 未丢失
    const afterMap = await (await request.get('/api/map', { headers: authHeaders })).json()
    const ppNames = (afterMap?.data?.Objs?.PathPoint || []).map((p: any) => p.name)
    expect(ppNames).toContain('p_e2e_mark')
    expect((afterMap?.data?.Objs?.AvoidArea || []).length).toBeGreaterThanOrEqual(1)

    await page.getByTestId('editor-back').click()
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 10_000 })
    // 编辑后返回列表应换新 Blob 缩略图 URL（不被 30s HTTP 缓存粘滞）
    await expect
      .poll(async () => zoneBCard.locator('img.thumb-img').getAttribute('src'), { timeout: 10_000 })
      .not.toBe(thumbBefore)

    // 切暗色主题验证地图列表渲染与无水平溢出
    await request.put('/api/hmi/settings', { headers: authHeaders, data: { theme: 'dark' } })
    await expect.poll(async () => page.evaluate(() => document.documentElement.getAttribute('data-hmi-theme'))).toBe('dark')
    await page.waitForTimeout(300)
    const overflowDark = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflowDark).toBeLessThanOrEqual(2)
    await request.put('/api/hmi/settings', { headers: authHeaders, data: { theme: 'light' } })

    // 4. 若建图演示服务在线，同步验证「+ 新建地图 / 建图草稿」入口
    const mappingStatus = await request.get('http://127.0.0.1:19010/api/v1/mapping/status').catch(() => null)
    if (mappingStatus?.ok()) {
      await request.post('/api/site/unlock', {
        headers: authHeaders,
        data: { local: true, force: true }
      })
      await page.getByTestId('hmi-maps-new').click()
      const online = page.getByRole('button', { name: '在线建图' })
      await expect(online).toBeVisible({ timeout: 10_000 })
      if (await online.isEnabled()) {
        await online.click()
        await page.getByRole('button', { name: '重新检查' }).click()
        await expect(page.getByText('已就绪')).toBeVisible({ timeout: 15_000 })
        await page.getByRole('button', { name: '开始建图' }).click()
        await expect(page.getByText('建图中')).toBeVisible({ timeout: 15_000 })
        await page.getByRole('button', { name: '取消建图' }).click()
        await page.getByRole('button', { name: '确定' }).click()
        await expect(online).toBeVisible({ timeout: 10_000 })
      }
      await page.getByTestId('back-to-vehicle-maps').click()
      await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 10_000 })
    }
  } finally {
    if (origZoneBData) {
      await request.put('/api/hmi/maps/zone-b.json', {
        headers: authHeaders,
        data: { data: origZoneBData, reload: false }
      })
    }
    if (origUmcl3Data) {
      await request.put('/api/hmi/maps/umcl-map3.json', {
        headers: authHeaders,
        data: { data: origUmcl3Data, reload: false }
      })
    }
    await request.post(`/api/hmi/maps/${encodeURIComponent(origActive)}/activate`, {
      headers: authHeaders
    })
  }
})
