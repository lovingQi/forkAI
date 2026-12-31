import { expect, test } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, pairViaUI, unlockSiteViaUI } from '../helpers'

test('用例19：手机/PC 端统一车端地图管理、2D/3D 定位模式切换与 3D 发布编辑闭环', async ({ page, request }) => {
  test.setTimeout(120_000)
  await ensureSetupCompleted(request)
  await pairViaUI(page)

  // 1. 进入手机/PC 端 /mapping，确认顶部具备「车端地图管理」与「2D/3D 定位」切换器
  await page.getByRole('link', { name: '地图管理' }).click()
  await expect(page).toHaveURL(/#\/mapping/)
  await expect(page.getByTestId('web-maps-workspace')).toBeVisible({ timeout: 10_000 })
  await expect(page.getByTestId('remote-site-hint')).toBeVisible()
  await expect(page.getByTestId('loc-mode-2d')).toBeVisible()
  await expect(page.getByTestId('loc-mode-3d')).toBeVisible()

  // 2. 切换到「车端地图管理」页签，查看统一卡片列表与无删除按钮
  await page.getByTestId('back-to-vehicle-maps').click()
  await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 10_000 })
  const cards = page.getByTestId('vehicle-map-card')
  await expect(cards.first()).toBeVisible({ timeout: 10_000 })
  await expect(cards.first().getByRole('button', { name: /删除/ })).toHaveCount(0)
  await expect(cards.first().getByTestId('map-dimension-tag')).toHaveText('2D')

  // 3. 现场解锁后，切换为 3D 定位模式并验证模式不匹配提示条与 2D 卡片禁切
  await unlockSiteViaUI(page, request)
  await expect(page.getByTestId('remote-site-hint')).toBeHidden()
  const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
  const authHeaders = token ? { Authorization: `Bearer ${token}` } : {}

  try {
    await page.getByTestId('loc-mode-3d').click()
    await page.getByRole('button', { name: '确认切换' }).click()
    await expect(page.getByTestId('loc-mode-3d')).toHaveClass(/on/, { timeout: 10_000 })
    await expect(page.getByTestId('map-mode-mismatch-banner')).toBeVisible({ timeout: 10_000 })
    const zoneBCard = page.locator('[data-testid="vehicle-map-card"][data-map-name="zone-b.json"]')
    await expect(zoneBCard.getByTestId('map-activate-btn')).toBeDisabled()
    await expect(zoneBCard.getByTestId('map-activate-btn')).toContainText('模式不匹配')

    // 4. 在手机/PC 端建图页直接发布已有或新建的 3D 工程到车端统一目录
    await page.getByTestId('tab-mapping-drafts').click()
    const existingPublishBtn = page.locator('li', { hasText: '3D' }).first().getByTestId('publish-map')
    const hasExisting3d = await existingPublishBtn.isVisible({ timeout: 3000 }).catch(() => false)
    if (hasExisting3d) {
      await existingPublishBtn.click()
    } else {
      await page.getByRole('button', { name: '3D', exact: true }).click({ timeout: 10_000 })
      const online = page.getByRole('button', { name: '在线建图' })
      await expect(online).toBeEnabled({ timeout: 10_000 })
      await online.click({ timeout: 10_000 })
      await page.getByRole('button', { name: '重新检查' }).click({ timeout: 10_000 })
      await expect(page.getByText('已就绪')).toBeVisible({ timeout: 15_000 })
      await page.getByRole('button', { name: '开始建图' }).click({ timeout: 10_000 })
      await expect(page.getByText('建图中')).toBeVisible({ timeout: 20_000 })
      await expect(page.getByText(/接收 [1-9]/)).toBeVisible({ timeout: 15_000 })
      await page.getByRole('button', { name: '完成并保存' }).click({ timeout: 10_000 })
      await expect(page.getByTestId('result-publish-map')).toBeVisible({ timeout: 20_000 })
      await page.getByTestId('result-publish-map').click({ timeout: 10_000 })
    }
    await expect(page.getByTestId('publish-draft-modal')).toBeVisible()
    const asset3d = `web-yard-3d-${Date.now().toString(36)}`
    await page.getByTestId('publish-target-name').fill(asset3d)
    await page.locator('[data-testid="publish-draft-modal"] input[type="checkbox"]').check()
    await page.getByTestId('publish-draft-confirm').click()

    // 5. 自动回到车端地图列表，看到 3D 地图卡片（带 3D 角标、缩略图、无删除按钮）以及分开显示的地图安装/定位跟踪状态
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 20_000 })
    const card3d = page.locator(`[data-testid="vehicle-map-card"][data-map-name="${asset3d}"]`)
    await expect(card3d).toBeVisible({ timeout: 10_000 })
    await expect(card3d.locator('.card-name')).toHaveText(asset3d)
    await expect(card3d.getByTestId('map-dimension-tag')).toHaveText('3D')
    await expect(card3d.locator('img.thumb-img')).toBeVisible({ timeout: 10_000 })
    await expect(card3d.getByRole('button', { name: /删除/ })).toHaveCount(0)
    await expect(page.getByTestId('configured-map-name')).toHaveText(`${asset3d}/project.json`, { timeout: 10_000 })
    await expect(page.getByTestId('loc3d-status-bar')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('loc3d-status-bar')).toContainText(asset3d)
    await expect(page.getByTestId('loc3d-install-badge')).toContainText('地图已生效', { timeout: 10_000 })
    await expect(page.getByTestId('loc3d-tracking-badge')).toContainText('等待初始位姿', { timeout: 10_000 })
    await expect(page.getByTestId('loc3d-anomaly-detail')).toContainText('WAITING_INITIAL_POSE')

    // 5a. 切回后台调试屏主页，验证车况面板「地图」显示 3D 目录名（asset3d）而非 project.json 内部名
    await page.getByRole('link', { name: '监控总览' }).click()
    await expect(page.locator('.status-panel')).toContainText(asset3d, { timeout: 10_000 })

    // 5a-2. 用独立页面验证车载屏首页「当前地图」卡片同样显示 3D 目录名（asset3d），且顶栏显示「调试屏控制」
    const hmiPage = await page.context().newPage()
    try {
      await hmiPage.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
      await expect(hmiPage.getByTestId('hmi-home')).toBeVisible({ timeout: 15_000 })
      await expect(hmiPage.getByTestId('hmi-home-map')).toContainText(asset3d, { timeout: 10_000 })
      await expect(hmiPage.getByTestId('hmi-status-bar')).toContainText('调试屏控制', { timeout: 10_000 })
    } finally {
      await hmiPage.close()
    }

    // 切回手机/PC 端地图管理页继续后续验收
    await page.getByRole('link', { name: '地图管理' }).click()
    await expect(page.getByTestId('web-maps-workspace')).toBeVisible({ timeout: 10_000 })
    await page.getByTestId('back-to-vehicle-maps').click()
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 10_000 })

    // 5b. 模拟重定位后定位状态进入 TRACKING（正常态仅简显「定位成功」且不展开异常详情）
    await request.post('/api/control/localize', {
      headers: authHeaders,
      data: { target: 'pose', poseX: 0, poseY: 0, poseTh: 0 }
    })
    await expect(page.getByTestId('loc3d-tracking-badge')).toContainText('定位成功', { timeout: 10_000 })
    await expect(page.getByTestId('loc3d-anomaly-detail')).toHaveCount(0)

    // 5c. 异常态前端验收：发布第二张 3D 图并注入加载失败/ERROR/索引未保存重试闭环
    await page.getByTestId('tab-mapping-drafts').click()
    await page.locator('li', { hasText: '3D' }).first().getByTestId('publish-map').click()
    await expect(page.getByTestId('publish-draft-modal')).toBeVisible()
    const asset3d2 = `web-yard-3d-b-${Date.now().toString(36)}`
    await page.getByTestId('publish-target-name').fill(asset3d2)
    await page.locator('[data-testid="publish-draft-modal"] input[type="checkbox"]').uncheck()
    await page.getByTestId('publish-draft-confirm').click()
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 20_000 })
    const card3d2 = page.locator(`[data-testid="vehicle-map-card"][data-map-name="${asset3d2}"]`)
    await expect(card3d2).toBeVisible({ timeout: 10_000 })

    // 5c-1. 注入 3D 加载失败 -> 地图安装角标必须显示红色「加载失败」，不得误报「已生效 · 启动选择未保存」
    await request.post('http://127.0.0.1:8080/api/debug/loc3d', { data: { fail_error: 'pcd corrupted', delay_ms: 80 } })
    await card3d2.getByTestId('map-activate-btn').click()
    await page.getByRole('button', { name: '确认切换' }).click()
    await expect(page.getByTestId('loc3d-install-badge')).toContainText('加载失败', { timeout: 10_000 })
    await expect(page.getByTestId('loc3d-install-badge')).toHaveClass(/danger/)
    await expect(page.getByTestId('map-index-unsaved-banner')).toHaveCount(0)

    // 5c-2. 注入索引写入失败 -> 弹出「启动选择未保存」横幅并点击「重试保存启动选择」闭环成功
    await request.post('http://127.0.0.1:8080/api/debug/loc3d', { data: { reset: true, delay_ms: 80, index_save_failed: true } })
    await card3d2.getByTestId('map-activate-btn').click()
    await page.getByRole('button', { name: '确认切换' }).click()
    await expect(page.getByTestId('map-index-unsaved-banner')).toBeVisible({ timeout: 10_000 })
    await request.post('http://127.0.0.1:8080/api/debug/loc3d', { data: { index_save_failed: false } })
    await page.getByTestId('retry-save-map-index').click()
    await expect(page.getByTestId('map-index-unsaved-banner')).toHaveCount(0, { timeout: 10_000 })
    await expect(page.getByTestId('configured-map-name')).toHaveText(`${asset3d2}/project.json`, { timeout: 10_000 })

    // 5c-3. 注入 ERROR 态 -> 地图安装显示红色「定位异常」、定位状态显示「定位异常」并展开 ERROR 详情
    await request.post('http://127.0.0.1:8080/api/debug/loc3d', { data: { phase_name: 'ERROR', last_map_error: 'ndt fatal', detail: 'ndt fatal' } })
    await expect(page.getByTestId('loc3d-install-badge')).toContainText('定位异常', { timeout: 10_000 })
    await expect(page.getByTestId('loc3d-install-badge')).toHaveClass(/danger/)
    await expect(page.getByTestId('loc3d-tracking-badge')).toContainText('定位异常', { timeout: 10_000 })
    await expect(page.getByTestId('loc3d-anomaly-detail')).toContainText('定位异常 (ERROR)', { timeout: 10_000 })
    await expect(page.getByTestId('loc3d-anomaly-detail')).toContainText('ndt fatal', { timeout: 10_000 })
    await request.post('http://127.0.0.1:8080/api/debug/loc3d', { data: { reset: true } })

    // 6. 打开 3D 地图编辑器：隐藏「另存为」、确认深色 HUD 下主按钮文字为深色（非绿底白字）
    await card3d.getByTestId('map-edit-btn').click()
    await expect(page.getByTestId('map-editor')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('save-as-button')).toHaveCount(0)
    const saveBtnColor = await page.getByTestId('save-button').evaluate((el) => getComputedStyle(el).color)
    expect(saveBtnColor).toBe('rgb(10, 16, 12)')
    await page.getByTestId('editor-back').click()
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 10_000 })

    // 6b. 编辑当前活跃 3D 地图（asset3d2）做平移变换并保存 -> 提示重载 3D 地图 -> “稍后再说”回列表可见「变换待重载 3D」-> 点击「重载 3D 地图」触发感知异步重载闭环
    await request.post('/api/control/localize', {
      headers: authHeaders,
      data: { target: 'pose', poseX: 0, poseY: 0, poseTh: 0 }
    })
    await expect(page.getByTestId('loc3d-tracking-badge')).toContainText('定位成功', { timeout: 10_000 })

    await card3d2.getByTestId('map-edit-btn').click()
    await expect(page.getByTestId('map-editor')).toBeVisible({ timeout: 10_000 })
    await page.getByTestId('tool-transform').click()
    await page.getByTestId('transform-x').fill('250')
    await page.getByTestId('transform-apply').click()
    await page.getByTestId('save-button').click()
    await expect(page.getByTestId('reload-prompt-modal')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('reload-prompt-modal')).toContainText('当前 3D 地图坐标变换已保存')
    await expect(page.getByTestId('reload-prompt-confirm')).toContainText('立即重载 3D 地图')
    await page.getByRole('button', { name: '稍后再说' }).click()
    await page.getByTestId('editor-back').click()
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 10_000 })

    await expect(card3d2.getByTestId('map-needs-3d-reload')).toBeVisible({ timeout: 10_000 })
    await expect(card3d2.getByTestId('map-reload-btn')).toContainText('重载 3D 地图')
    await card3d2.getByTestId('map-reload-btn').click()
    await expect(page.getByTestId('loc3d-install-badge')).toContainText('地图已生效', { timeout: 15_000 })
    await expect(page.getByTestId('loc3d-tracking-badge')).toContainText('等待初始位姿', { timeout: 15_000 })
    await expect(card3d2.getByTestId('map-needs-3d-reload')).toHaveCount(0, { timeout: 10_000 })
    await expect(card3d2.getByTestId('map-reload-btn')).toContainText('重载缓存', { timeout: 10_000 })

    // 6c. 编辑器弹窗直接点击「立即重载 3D 地图」：由父级单轮询驱动并在编辑器内收敛提示，返回后确认状态同步
    await request.post('/api/control/localize', {
      headers: authHeaders,
      data: { target: 'pose', poseX: 0, poseY: 0, poseTh: 0 }
    })
    await expect(page.getByTestId('loc3d-tracking-badge')).toContainText('定位成功', { timeout: 10_000 })
    await card3d2.getByTestId('map-edit-btn').click()
    await expect(page.getByTestId('map-editor')).toBeVisible({ timeout: 10_000 })
    await page.getByTestId('tool-transform').click()
    await page.getByTestId('transform-y').fill('150')
    await page.getByTestId('transform-apply').click()
    await page.getByTestId('save-button').click()
    await expect(page.getByTestId('reload-prompt-confirm')).toContainText('立即重载 3D 地图', { timeout: 10_000 })
    await page.getByTestId('reload-prompt-confirm').click()
    await expect(page.getByTestId('editor-message')).toContainText('3D 地图已重新载入', { timeout: 15_000 })
    await page.getByTestId('editor-back').click()
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('loc3d-install-badge')).toContainText('地图已生效', { timeout: 10_000 })
    await expect(page.getByTestId('loc3d-tracking-badge')).toContainText('等待初始位姿', { timeout: 10_000 })
    await expect(card3d2.getByTestId('map-needs-3d-reload')).toHaveCount(0, { timeout: 10_000 })

    // 6d. 仅编辑/保存 3D 地图而不做坐标变换：提示普通「立即重载车端」且不中断 3D TRACKING 定位
    await request.post('/api/control/localize', {
      headers: authHeaders,
      data: { target: 'pose', poseX: 0, poseY: 0, poseTh: 0 }
    })
    await expect(page.getByTestId('loc3d-tracking-badge')).toContainText('定位成功', { timeout: 10_000 })
    await card3d2.getByTestId('map-edit-btn').click()
    await expect(page.getByTestId('map-editor')).toBeVisible({ timeout: 10_000 })
    await page.getByTestId('save-button').click()
    await expect(page.getByTestId('reload-prompt-modal')).toContainText('当前地图已保存', { timeout: 10_000 })
    await expect(page.getByTestId('reload-prompt-confirm')).toContainText('立即重载车端')
    await page.getByTestId('reload-prompt-confirm').click()
    await expect(page.getByTestId('reload-prompt-modal')).toHaveCount(0, { timeout: 10_000 })
    await page.getByTestId('editor-back').click()
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('loc3d-tracking-badge')).toContainText('定位成功', { timeout: 10_000 })

    // 7. 窄屏（390×844）检查无明显水平溢出
    await page.setViewportSize({ width: 390, height: 844 })
    const overflowX = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflowX).toBeLessThanOrEqual(4)
  } finally {
    // 恢复 2D 定位模式并激活 umcl-map3.json
    if (token) {
      await request.put('/api/hmi/maps/mode', { headers: authHeaders, data: { mode: '2d' } }).catch(() => {})
      await request.post('/api/hmi/maps/umcl-map3.json/activate', { headers: authHeaders }).catch(() => {})
    }
  }
})
