import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, pairViaUI, unlockSiteViaUI } from '../helpers'

test('用例8：基本控制', async ({ page, request }) => {
  await ensureSetupCompleted(request)
  await pairViaUI(page)
  await unlockSiteViaUI(page, request)
  await expect(page.getByTestId('header-auto-mode')).toContainText('自动模式')
  await expect(page.getByTestId('status-auto-mode')).toContainText('自动模式')

  await page.getByRole('link', { name: '手动遥控' }).click()
  await expect(page).toHaveURL(/#\/control/)
  await expect(page.getByTestId('control-auto-mode')).toContainText('自动模式')

  try {
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { auto_mode: false, omitAutoMode: false }
    })
    await expect(page.getByTestId('header-auto-mode')).toContainText('手动模式')
    await expect(page.getByTestId('control-auto-mode')).toContainText('手动模式')
    await expect(page.getByTestId('control-manual-banner')).toBeVisible()
  } finally {
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { auto_mode: true, omitAutoMode: false }
    })
  }
  await expect(page.getByTestId('header-auto-mode')).toContainText('自动模式')
  await expect(page.getByTestId('control-manual-banner')).toHaveCount(0)

  const forward = page.getByRole('button', { name: '前进', exact: true })
  const box = await forward.boundingBox()
  if (!box) throw new Error('前进按钮不可见')
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  await page.waitForTimeout(600)
  await page.mouse.up()
  await expect(page.getByText('避障开')).toBeVisible()

  await page.getByRole('button', { name: '急停' }).click()
  await expect(page.getByRole('button', { name: '解除急停' })).toBeVisible()
  // 恢复急停，避免 AlarmMonitor 2s 轮询在后续用例中清空现场锁
  await page.getByRole('button', { name: '解除急停' }).click()
  await page.getByRole('button', { name: '确定' }).click()
  await expect(page.getByRole('button', { name: '急停' })).toBeVisible()
})

test('用例8b：陀螺仪体感沙盒预览不发送控车指令', async ({ page, request }) => {
  await ensureSetupCompleted(request)
  await pairViaUI(page)
  await unlockSiteViaUI(page, request)

  const driveRequests: string[] = []
  page.on('request', (req) => {
    if (req.url().includes('/api/console/drive')) driveRequests.push(req.url())
  })

  await page.getByRole('link', { name: '手动遥控' }).click()
  await expect(page).toHaveURL(/#\/control/)

  await page.getByTestId('control-mode-gyro').click()
  const sandbox = page.getByTestId('gyro-sandbox')
  await expect(sandbox).toBeVisible()
  await expect(sandbox).toContainText('不会发送任何控车指令')

  await sandbox.getByRole('button', { name: '拖拽模拟' }).click()
  const radar = sandbox.locator('.radar-wrap')
  const box = await radar.boundingBox()
  if (!box) throw new Error('姿态雷达不可见')

  const cx = box.x + box.width / 2
  const cy = box.y + box.height / 2
  await page.mouse.move(cx, cy)
  await page.mouse.down()
  await page.mouse.move(cx - box.width * 0.28, cy - box.height * 0.28, { steps: 5 })
  await expect(sandbox.locator('.intent-chip')).toContainText('前进左转')
  await page.mouse.up()
  await expect(sandbox.locator('.intent-chip')).toContainText('未使能')

  expect(driveRequests).toEqual([])
})

test('用例8c：陀螺仪实车控制模式切换、禁拖拽、真实传感下发、死区即停与松手停车', async ({ page, request }) => {
  await ensureSetupCompleted(request)
  await pairViaUI(page)
  await unlockSiteViaUI(page, request)

  const vectorPayloads: any[] = []
  const stopPayloads: any[] = []
  page.on('request', (req) => {
    if (req.url().endsWith('/api/console/drive/vector') && req.method() === 'POST') {
      try {
        vectorPayloads.push(req.postDataJSON())
      } catch {
        vectorPayloads.push({})
      }
    }
    if (req.url().endsWith('/api/console/drive/stop') && req.method() === 'POST') {
      try {
        stopPayloads.push(req.postDataJSON())
      } catch {
        stopPayloads.push({})
      }
    }
  })

  await page.getByRole('link', { name: '手动遥控' }).click()
  await expect(page).toHaveURL(/#\/control/)
  await expect(page.getByTestId('control-auto-mode')).toContainText('自动模式')

  // 用例8 结束时会留下软件急停锁存，先等待控制台状态加载并解除急停
  const estopLocked = page.getByText('急停锁定')
  if (await estopLocked.isVisible().catch(() => false)) {
    await page.getByRole('button', { name: '解除急停' }).click()
    await page.getByRole('button', { name: '确定' }).click()
  }
  await expect(page.getByText('未急停')).toBeVisible()

  // 每次进入默认沙盒
  await page.getByTestId('control-mode-gyro').click()
  const sandbox = page.getByTestId('gyro-sandbox')
  await expect(sandbox.getByTestId('gyro-sandbox-banner')).toBeVisible()

  // 切入实车模式需二次确认
  await sandbox.getByTestId('gyro-mode-live').click()
  await expect(page.getByText('切入实车体感控制')).toBeVisible()
  await page.getByRole('button', { name: '确认切入实车' }).click()

  // 实车态红框警示 + 禁止拖拽模拟 + 未启用陀螺仪时使能按钮禁用
  await expect(sandbox.getByTestId('gyro-live-banner')).toBeVisible()
  await expect(sandbox.getByRole('button', { name: /拖拽模拟/ })).toHaveCount(0)
  await expect(sandbox.getByTestId('gyro-live-blocked')).toContainText('真实手机陀螺仪')
  const deadman = sandbox.getByTestId('gyro-deadman-btn')
  await expect(deadman).toBeDisabled()

  // 启用陀螺仪并启动 50ms 持续 IMU 流（模拟真实手机 20Hz 传感器输出）
  await sandbox.getByRole('button', { name: '启用陀螺仪' }).click()
  await page.evaluate(() => {
    const w = window as any
    w.__imuBeta = 45
    w.__imuGamma = 0
    w.__imuRunning = true
    const emit = () => {
      if (!w.__imuRunning) return
      const ev = new Event('deviceorientation') as any
      ev.beta = w.__imuBeta
      ev.gamma = w.__imuGamma
      ev.alpha = 0
      window.dispatchEvent(ev)
    }
    emit()
    emit()
    w.__imuTimer = window.setInterval(emit, 50)
  })
  try {
    await expect(sandbox).toContainText('陀螺仪在线')
    await expect(deadman).toBeEnabled()

    // 按住死人开关 -> 触发握手 + 平滑前倾左倾下发实车向量 -> 平滑回正死区即时刹停 -> 多指保护 -> 传感断流保护
    const box = await deadman.boundingBox()
    if (!box) throw new Error('使能区不可见')
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
    await page.mouse.down()
    await expect(deadman).toContainText('实车体感行驶中')

    // 正常较快前倾 20°（beta 45 -> 25）、左倾 18°（gamma 0 -> -18），不应误触发姿态突变保护
    await page.evaluate(async () => {
      const w = window as any
      for (let i = 1; i <= 5; i++) {
        w.__imuBeta = 45 - 4 * i
        w.__imuGamma = -3.6 * i
        await new Promise((r) => setTimeout(r, 30))
      }
    })

    await expect
      .poll(
        () =>
          vectorPayloads.some(
            (p) => Number(p.trans) > 0 && Number(p.trans) <= 1000 && Number(p.rot) > 0 && Number(p.rot) <= 50
          ),
        { timeout: 3000 }
      )
      .toBe(true)

    // 平滑回正到零点（死区）应立即下发 (0, 0) 刹停帧
    const beforeDzLen = vectorPayloads.length
    await page.evaluate(async () => {
      const w = window as any
      for (let i = 1; i <= 10; i++) {
        w.__imuBeta = 25 + 2 * i
        w.__imuGamma = -18 + 1.8 * i
        await new Promise((r) => setTimeout(r, 40))
      }
    })
    await expect
      .poll(() => vectorPayloads.slice(beforeDzLen).some((p) => p.trans === 0 && p.rot === 0 && p.start === false), {
        timeout: 3000
      })
      .toBe(true)

    // 松手立即发 drive/stop 且带 sessionId，并校验车端速度归零
    const stopCountBefore = stopPayloads.length
    await page.mouse.up()
    await expect
      .poll(() => stopPayloads.length > stopCountBefore && Boolean(stopPayloads[stopPayloads.length - 1]?.sessionId), {
        timeout: 3000
      })
      .toBe(true)

    // 多指误触死人区应静默忽略（保持行驶、不重标零点、不无故急停）
    await page.mouse.down()
    await expect(deadman).toContainText('实车体感行驶中')
    await page.evaluate(() => {
      const btn = document.querySelector('[data-testid="gyro-deadman-btn"]')
      if (btn) {
        btn.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerId: 99, pointerType: 'touch', button: 0 }))
      }
    })
    await expect(deadman).toContainText('实车体感行驶中')
    await page.mouse.up()

    // 传感器数据流中断 >1500ms 应自动安全停车，禁止冻结倾角续期看门狗
    await page.mouse.down()
    await expect(deadman).toContainText('实车体感行驶中')
    await page.evaluate(() => {
      const w = window as any
      w.__imuRunning = false
    })
    await expect(deadman).toContainText('传感器数据中断', { timeout: 4000 })
    await page.mouse.up()

    const stateRes = await request.get('http://127.0.0.1:8080/api/state')
    const state = await stateRes.json()
    expect(state.vel).toBe('0,0,0')
  } finally {
    await page.evaluate(() => {
      const w = window as any
      if (w.__imuTimer) window.clearInterval(w.__imuTimer)
    })
  }
})
