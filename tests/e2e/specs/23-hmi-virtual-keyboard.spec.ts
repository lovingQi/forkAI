import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例23：车载屏虚拟键盘（数字/IP/英文符号/离线拼音/密码面板/语音填字）', async ({ page, request }) => {
  test.setTimeout(120_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })

  const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
  const headers = { Authorization: `Bearer ${token}` }

  try {
    // 1. 快速下发：数字/小数键盘（支持负号与退格）
    await page.getByRole('button', { name: '快速下发' }).click()
    await page.getByRole('button', { name: /原地旋转/ }).click()
    const angleInput = page.locator('input.num-input')
    await angleInput.click()
    const vk = page.getByTestId('hmi-virtual-keyboard')
    await expect(vk).toBeVisible()
    await expect(vk).toHaveAttribute('data-kb-mode', 'decimal')
    await vk.getByTestId('hmi-vk-clear').click()
    await vk.getByTestId('hmi-vk-sign').click()
    await vk.getByTestId('hmi-vk-numpad').getByRole('button', { name: '9', exact: true }).click()
    await vk.getByTestId('hmi-vk-numpad').getByRole('button', { name: '0', exact: true }).click()
    await expect(angleInput).toHaveValue('-90')
    await vk.getByTestId('hmi-vk-done').click()
    await expect(vk).toBeHidden()

    // 2. 更多设置 -> 网络设置：IP 专用键盘 & WiFi 密码明文切换 + 符号键盘
    await page.locator('.back-btn').click()
    await expect(page.getByTestId('hmi-home')).toBeVisible()
    await page.getByRole('button', { name: '更多设置' }).click()
    await page.getByRole('button', { name: '网络设置' }).click()
    await page.getByTestId('hmi-net-mode-static').click()

    const ipInput = page.getByLabel('IP 地址', { exact: true })
    await ipInput.click()
    await expect(vk).toBeVisible()
    await expect(vk).toHaveAttribute('data-kb-mode', 'ip')
    const numpad = vk.getByTestId('hmi-vk-numpad')
    await numpad.getByRole('button', { name: '清空', exact: true }).click()
    for (const ch of ['1', '0', '.', '0', '.', '1', '.', '8']) {
      if (ch === '.') await vk.getByTestId('hmi-vk-dot').click()
      else await numpad.getByRole('button', { name: ch, exact: true }).click()
    }
    await expect(ipInput).toHaveValue('10.0.1.8')

    // 切到 WiFi 密码输入框：自动切 ASCII 模式、掩码隐藏、支持明文切换与符号页
    const pwdInput = page.getByLabel('WiFi 密码', { exact: true })
    await pwdInput.click()
    await expect(vk).toHaveAttribute('data-kb-mode', 'ascii')
    await vk.getByTestId('hmi-vk-shift').click()
    await vk.locator('[data-key="a"]').click()
    await vk.locator('[data-key="b"]').click()
    await vk.getByTestId('hmi-vk-123').click()
    await expect(vk).toHaveAttribute('data-kb-mode', 'symbols')
    await vk.getByTestId('hmi-vk-symbols').getByRole('button', { name: '1', exact: true }).click()
    await vk.getByTestId('hmi-vk-symbols').getByRole('button', { name: '@', exact: true }).click()
    await expect(pwdInput).toHaveValue('Ab1@')
    await expect(vk.getByTestId('hmi-vk-preview')).toHaveText('••••')
    await vk.getByTestId('hmi-vk-toggle-pwd').click()
    await expect(vk.getByTestId('hmi-vk-preview')).toHaveText('Ab1@')
    await vk.getByTestId('hmi-vk-done').click()
    await expect(vk).toBeHidden()

    // 3. 显示与声音 -> 唤醒词：离线拼音（全拼 + 简拼 + 候选词）+ 语音填字按钮可见
    await page.getByRole('button', { name: '显示与声音' }).click()
    const wakeInput = page.getByTestId('wake-word-input')
    await wakeInput.click()
    await expect(vk).toBeVisible()
    await expect(vk).toHaveAttribute('data-kb-mode', 'zh')
    await expect(vk.getByTestId('hmi-vk-dictate')).toBeVisible()
    await vk.getByTestId('hmi-vk-clear').click()

    // 离线拼音整词匹配：nihaojiuwu -> 你好玖物
    for (const k of 'nihaojiuwu') {
      await vk.locator(`[data-key="${k}"]`).click()
    }
    await expect(vk.getByTestId('hmi-vk-cand-0')).toContainText('你好玖物')
    await vk.getByTestId('hmi-vk-cand-0').click()
    await expect(wakeInput).toHaveValue('你好玖物')

    // 离线简拼匹配：cdz -> 充电桩
    await vk.getByTestId('hmi-vk-clear').click()
    for (const k of 'cdz') {
      await vk.locator(`[data-key="${k}"]`).click()
    }
    await expect(vk.getByTestId('hmi-vk-cand-0')).toContainText('充电桩')
    await vk.getByTestId('hmi-vk-space').click()
    await expect(wakeInput).toHaveValue('充电桩')
    await vk.getByTestId('hmi-vk-done').click()
    await expect(vk).toBeHidden()

    // 4. 密码与安全：通过数字键盘设密码，再验证任务清单解锁弹出 HmiPasswordPad 而不是 ElMessageBox.prompt
    await page.getByRole('button', { name: '密码与安全' }).click()
    const newPwd = page.getByPlaceholder('新密码，4 到 12 位数字')
    await newPwd.click()
    await expect(vk).toHaveAttribute('data-kb-mode', 'numeric')
    for (const d of '2580') {
      await vk.getByTestId('hmi-vk-numpad').getByRole('button', { name: d, exact: true }).click()
    }
    const againPwd = page.getByPlaceholder('再输入一次')
    await againPwd.click()
    for (const d of '2580') {
      await vk.getByTestId('hmi-vk-numpad').getByRole('button', { name: d, exact: true }).click()
    }
    await page.getByRole('button', { name: '保存密码' }).click()
    await expect(page.getByRole('button', { name: '清除密码' })).toBeVisible()

    // 重新进入首页以清空内存态 unlockToken，再从任务清单点编辑触发 HmiPasswordModal
    await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
    await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })
    // 先创建一个临时任务用于测试任务清单的解锁按钮
    const freshToken = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
    const created = await request.post('/api/flows', {
      headers: { Authorization: `Bearer ${freshToken}` },
      data: {
        name: '键盘解锁测试任务',
        entry: 'n1',
        nodes: [{ id: 'n1', type: 'auto_drive', params: { goal_name: 'p1' } }],
        edges: [],
        meta: { source: 'hmi', version: 1 }
      }
    })
    expect(created.ok()).toBeTruthy()
    const createdId = (await created.json()).id

    try {
      await page.getByRole('button', { name: '任务清单' }).click()
      const card = page.locator('.card', { hasText: '键盘解锁测试任务' })
      await expect(card).toBeVisible()
      await card.getByRole('button', { name: '编辑' }).click()
      const pwdModal = page.getByTestId('hmi-password-modal')
      await expect(pwdModal).toBeVisible()
      for (const d of '2580') {
        await pwdModal.getByRole('button', { name: d, exact: true }).click()
      }
      await pwdModal.getByRole('button', { name: '确定' }).click()
      await expect(pwdModal).toBeHidden()
      await expect(page.getByTestId('hmi-task-editor')).toBeVisible()
    } finally {
      await request.delete(`/api/flows/${encodeURIComponent(createdId)}`, {
        headers: { Authorization: `Bearer ${freshToken}` }
      })
    }
  } finally {
    const curToken = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token')).catch(() => token)
    await request.post('/api/hmi/password', {
      headers: { Authorization: `Bearer ${curToken || token}` },
      data: { old: '2580', new: '' }
    })
  }
})
