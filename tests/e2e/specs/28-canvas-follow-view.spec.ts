import { expect, test } from '@playwright/test'
import { ensureSetupCompleted, pairViaUI } from '../helpers'

const MOCK_BASE = 'http://127.0.0.1:8080'

test('用例28：监控进入即以车辆居中，支持视角跟随模式、拖动退出与单次回中', async ({ page, request }) => {
  test.setTimeout(90_000)
  await ensureSetupCompleted(request)

  // 设置一个明显偏离地图几何中心的车端位姿，验证不会落到整图包围盒中心
  const startPose: [number, number, number] = [17390, 6274, -92]
  const movedPose1: [number, number, number] = [13200, 3100, -45]
  const movedPose2: [number, number, number] = [9400, -1500, 10]

  await request.post(`${MOCK_BASE}/api/debug/state`, {
    data: { alarm: 'normal', pose: startPose }
  })

  try {
    await page.setViewportSize({ width: 1440, height: 900 })
    await pairViaUI(page)

    const canvas = page.locator('.canvas-el')
    const followBtn = page.getByTestId('btn-follow-vehicle')
    const recenterBtn = page.getByTestId('btn-recenter')

    await expect(canvas).toBeVisible({ timeout: 10_000 })
    await expect(followBtn).toBeVisible()
    await expect(recenterBtn).toBeVisible()

    // 1. 首次进入监控即以车辆位置为中心（而非整图几何中心）
    await expect
      .poll(async () => {
        const cx = Number(await canvas.getAttribute('data-view-cx'))
        const cy = Number(await canvas.getAttribute('data-view-cy'))
        return Math.hypot(cx - startPose[0], cy - startPose[1])
      }, { timeout: 10_000 })
      .toBeLessThan(50)

    // 默认自由视角：未开启持续跟随
    await expect(followBtn).toHaveText('视角跟随')
    await expect(followBtn).toHaveAttribute('aria-pressed', 'false')

    // 2. 开启「视角跟随」后，车辆位姿移动时镜头实时跟随锁定
    await followBtn.click()
    await expect(followBtn).toHaveText('跟随中')
    await expect(followBtn).toHaveAttribute('aria-pressed', 'true')

    await request.post(`${MOCK_BASE}/api/debug/state`, {
      data: { pose: movedPose1 }
    })
    await expect
      .poll(async () => {
        const cx = Number(await canvas.getAttribute('data-view-cx'))
        const cy = Number(await canvas.getAttribute('data-view-cy'))
        return Math.hypot(cx - movedPose1[0], cy - movedPose1[1])
      }, { timeout: 10_000 })
      .toBeLessThan(50)

    // 3. 切去其他页面再点回「监控」，既记住跟随状态，又立刻居中到当前车位
    await page.getByTestId('nav-item-mapping').click()
    await expect(page).toHaveURL(/#\/mapping/)
    await page.getByTestId('nav-item-dashboard').click()
    await expect(page).toHaveURL(/#\/$/)
    await expect(followBtn).toHaveText('跟随中')
    await expect
      .poll(async () => {
        const cx = Number(await canvas.getAttribute('data-view-cx'))
        const cy = Number(await canvas.getAttribute('data-view-cy'))
        return Math.hypot(cx - movedPose1[0], cy - movedPose1[1])
      }, { timeout: 10_000 })
      .toBeLessThan(50)

    // 4. 拖动画布自动退出跟随，车辆再移动时画面保持不动
    const box = await canvas.boundingBox()
    expect(box).not.toBeNull()
    const dragStartX = box!.x + box!.width / 2
    const dragStartY = box!.y + box!.height / 2
    await page.mouse.move(dragStartX, dragStartY)
    await page.mouse.down()
    await page.mouse.move(dragStartX + 120, dragStartY + 80, { steps: 6 })
    await page.mouse.up()

    await expect(followBtn).toHaveText('视角跟随')
    await expect(followBtn).toHaveAttribute('aria-pressed', 'false')
    // 等待拖动尾帧节流重绘完成再采样定格坐标
    await page.waitForTimeout(150)

    const draggedCx = Number(await canvas.getAttribute('data-view-cx'))
    const draggedCy = Number(await canvas.getAttribute('data-view-cy'))
    expect(Math.hypot(draggedCx - movedPose1[0], draggedCy - movedPose1[1])).toBeGreaterThan(500)

    await request.post(`${MOCK_BASE}/api/debug/state`, {
      data: { pose: movedPose2 }
    })
    await page.waitForTimeout(500)
    expect(Number(await canvas.getAttribute('data-view-cx'))).toBe(draggedCx)
    expect(Number(await canvas.getAttribute('data-view-cy'))).toBe(draggedCy)

    // 5. 点击「回中」单次居中到当前车位，但不强制开启持续跟随
    await recenterBtn.click()
    await expect
      .poll(async () => {
        const cx = Number(await canvas.getAttribute('data-view-cx'))
        const cy = Number(await canvas.getAttribute('data-view-cy'))
        return Math.hypot(cx - movedPose2[0], cy - movedPose2[1])
      }, { timeout: 5_000 })
      .toBeLessThan(50)
    await expect(followBtn).toHaveText('视角跟随')
    await expect(followBtn).toHaveAttribute('aria-pressed', 'false')
  } finally {
    await request.post(`${MOCK_BASE}/api/debug/state`, {
      data: { alarm: 'normal', pose: [-11696, -624, 90] }
    })
  }
})
