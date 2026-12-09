import { expect, test } from '@playwright/test'
import { ensureSetupCompleted, pairViaUI, unlockSiteViaUI } from '../helpers'

test('用例19：手机/PC 端统一车端地图管理、2D/3D 定位模式切换与 3D 发布编辑闭环', async ({ page, request }) => {
  test.setTimeout(120_000)
  await ensureSetupCompleted(request)
  await pairViaUI(page)

  // 1. 进入手机/PC 端 /mapping，确认顶部具备「车端地图管理」与「2D/3D 定位」切换器
  await page.getByRole('link', { name: '建图' }).click()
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

    // 5. 自动回到车端地图列表，看到 3D 地图卡片（带 3D 角标、缩略图、无删除按钮）
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 20_000 })
    const card3d = page.locator(`[data-testid="vehicle-map-card"][data-map-name="${asset3d}"]`)
    await expect(card3d).toBeVisible({ timeout: 10_000 })
    await expect(card3d.getByTestId('map-dimension-tag')).toHaveText('3D')
    await expect(card3d.locator('img.thumb-img')).toBeVisible({ timeout: 10_000 })
    await expect(card3d.getByRole('button', { name: /删除/ })).toHaveCount(0)
    await expect(page.getByTestId('configured-map-name')).toHaveText(`${asset3d}/project.json`)

    // 6. 打开 3D 地图编辑器：隐藏「另存为」、确认深色 HUD 下主按钮文字为深色（非绿底白字）
    await card3d.getByTestId('map-edit-btn').click()
    await expect(page.getByTestId('map-editor')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('save-as-button')).toHaveCount(0)
    const saveBtnColor = await page.getByTestId('save-button').evaluate((el) => getComputedStyle(el).color)
    expect(saveBtnColor).toBe('rgb(10, 16, 12)')
    await page.getByTestId('editor-back').click()
    await expect(page.getByTestId('vehicle-map-library')).toBeVisible({ timeout: 10_000 })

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
