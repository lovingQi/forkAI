import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例17：车载屏设置', async ({ page, request }) => {
  test.setTimeout(90_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })
  const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
  const headers = { Authorization: `Bearer ${token}` }
  const origProviders = await request
    .get('/api/voice/providers', { headers })
    .then((r) => (r.ok() ? r.json() : null))
    .catch(() => null)
  try {
    await page.getByRole('button', { name: '更多设置' }).click()
    await page.getByRole('button', { name: '网络设置' }).click()
    await expect(page.getByTestId('hmi-net-preferred')).toBeVisible()
    await expect(page.getByTestId('hmi-net-mode-dhcp')).toBeVisible()
    await expect(page.getByTestId('hmi-net-mode-static')).toBeVisible()
    await page.getByTestId('hmi-net-mode-dhcp').click()
    await expect(page.getByTestId('hmi-net-dhcp-card')).toBeVisible()
    await expect(page.getByTestId('hmi-net-dhcp-card').getByText('当前分配 IP')).toBeVisible()
    await page.getByTestId('hmi-net-mode-static').click()
    await expect(page.getByLabel('IP 地址', { exact: true })).toBeVisible()
    await expect(page.getByLabel('子网掩码', { exact: true })).toBeVisible()
    await expect(page.getByLabel('默认网关', { exact: true })).toBeVisible()
    await expect(page.getByLabel('DNS 服务器', { exact: true })).toBeVisible()
    await expect(page.getByPlaceholder('要 ping 的 IP')).toBeVisible()
    await page.getByRole('button', { name: '显示与声音' }).click()
    await page.getByRole('button', { name: '深色' }).click()
    await expect.poll(() => page.evaluate(() => document.documentElement.dataset.hmiTheme)).toBe('dark')
    await page.getByRole('button', { name: '浅色' }).click()

    await page.getByRole('button', { name: '语音模型' }).click()
    await expect(page.getByTestId('hmi-models-panel')).toBeVisible()
    await expect(page.getByTestId('hmi-models-asr').locator('.choice-card').first()).toBeVisible()
    await expect(page.getByTestId('hmi-models-llm').locator('.choice-card').first()).toBeVisible()
    await expect(page.getByTestId('hmi-models-tts').locator('.choice-card').first()).toBeVisible()
    await page.getByTestId('hmi-rules-off').click()
    await expect(page.getByTestId('hmi-rules-off')).toHaveClass(/\bon\b/)
    await page.getByTestId('hmi-rules-on').click()
    await expect(page.getByTestId('hmi-rules-on')).toHaveClass(/\bon\b/)
    await page.getByTestId('hmi-thinking-on').click()
    await expect(page.getByTestId('hmi-thinking-on')).toHaveClass(/\bon\b/)
    await page.getByTestId('hmi-thinking-off').click()
    await expect(page.getByTestId('hmi-thinking-off')).toHaveClass(/\bon\b/)

    await page.getByRole('button', { name: '密码与安全' }).click()
    await page.getByPlaceholder('新密码，4 到 12 位数字').fill('1234')
    await page.getByPlaceholder('再输入一次').fill('1234')
    await page.getByRole('button', { name: '保存密码' }).click()
    await expect(page.getByRole('button', { name: '清除密码' })).toBeVisible()

    await page.evaluate(() => {
      window.location.hash = '#/hmi'
    })
    await expect(page.getByTestId('hmi-home')).toBeVisible()
    await page.getByRole('button', { name: '更多设置' }).click()
    const pad = page.locator('.pad')
    await expect(pad).toBeVisible()
    for (const digit of '0000') await pad.getByRole('button', { name: digit, exact: true }).click()
    await pad.getByRole('button', { name: '确定' }).click()
    await expect(pad.getByText('密码不正确')).toBeVisible()
    for (const digit of '1234') await pad.getByRole('button', { name: digit, exact: true }).click()
    await pad.getByRole('button', { name: '确定' }).click()
    await expect(pad).toBeHidden()

    await page.getByRole('button', { name: '播报语' }).click()
    const card = page.locator('article', { hasText: '任务流开始' })
    await card.locator('textarea').fill('车载屏开始{name}')
    await card.getByRole('button', { name: '保存' }).click()
    await expect(card.locator('textarea')).toHaveValue('车载屏开始{name}')

    // 验证车载屏内容区拖拽滚动及防误触：从按钮上按住向上拖动应滚动面板且不触发按钮点击
    const paneBody = page.locator('.pane-body')
    const resetBtn = card.getByRole('button', { name: '恢复默认' })
    const btnBox = await resetBtn.boundingBox()
    expect(btnBox).not.toBeNull()
    const startX = btnBox!.x + btnBox!.width / 2
    const startY = btnBox!.y + btnBox!.height / 2
    await page.mouse.move(startX, startY)
    await page.mouse.down()
    await page.mouse.move(startX, startY - 160, { steps: 10 })
    await page.mouse.up()
    await expect.poll(() => paneBody.evaluate((el) => el.scrollTop)).toBeGreaterThan(60)
    await expect(card.locator('textarea')).toHaveValue('车载屏开始{name}')

    await page.getByRole('button', { name: '全部重置' }).click()
    await expect(card.locator('textarea')).toHaveValue('好的，开始执行{name}')
  } finally {
    await request.post('/api/hmi/password', { headers, data: { old: '1234', new: '' } })
    await request.put('/api/hmi/settings', { headers, data: { theme: 'light', volume: 80, idleSeconds: 60 } })
    if (origProviders) {
      await request.put('/api/voice/providers', {
        headers,
        data: {
          asrModel: origProviders.asr?.selected,
          ttsModel: origProviders.tts?.selected,
          ttsVoice: origProviders.ttsVoice?.selected,
          llmModel: origProviders.llm?.selected,
          nluRulesEnabled: origProviders.nluRulesEnabled,
          nluMaxIntents: origProviders.nluMaxIntents,
          llmThinkingEnabled: origProviders.llmThinkingEnabled
        }
      })
    }
  }
})
