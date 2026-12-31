import { expect, test } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, pairViaUI, unlockSiteViaUI } from '../helpers'

const MOCK_URL = process.env.MOCK_JARVIS_URL || 'http://127.0.0.1:8080'

test('用例26：后台调试屏与车载屏 3D 自动标定工作台（含 3D 激光 SE(2) 默认写入 + 货叉伸缩 + 回滚）', async ({
  page,
  request
}) => {
  test.setTimeout(90_000)
  await ensureSetupCompleted(request)
  await request.post(`${MOCK_URL}/api/debug/calibration`, {
    data: { reset: true, step_ms: 350, auto_mode: true }
  })

  // 1. 后台调试屏：配对、进入「自动标定」页、检查 3D 舞台与全部步骤条
  await pairViaUI(page)
  await page.getByRole('link', { name: '车辆标定' }).click()
  await expect(page).toHaveURL(/#\/calibration/)
  await expect(page.getByTestId('calibration-workbench')).toBeVisible({ timeout: 10_000 })
  await expect(page.getByTestId('calibration-3d-stage')).toBeVisible()
  await expect(page.getByTestId('cal-ribbon-CalLidar3dSe2')).toBeVisible()
  await expect(page.getByTestId('cal-ribbon-CalFork')).toBeVisible()

  // 未解锁现场锁时按钮被阻断
  await expect(page.getByTestId('cal-blocker-banner')).toContainText('现场解锁')
  await expect(page.getByTestId('cal-start-btn')).toBeDisabled()

  // 2. 现场解锁后，选中「3D 激光 SE(2)」套餐，确认干跑开关默认关闭（即默认自动写入）
  await unlockSiteViaUI(page, request)
  await page.getByTestId('cal-preset-lidar3d_se2').click()
  await expect(page.getByTestId('cal-dryrun-toggle')).not.toBeChecked()
  await expect(page.getByTestId('cal-start-btn')).toBeEnabled()

  // 点击开始 -> 确认净空弹窗 -> 跑完看到 3D 质检卡 + Diff + 重启提示
  await page.getByTestId('cal-start-btn').click()
  await expect(page.getByTestId('cal-confirm-modal')).toBeVisible()
  await page.getByTestId('cal-confirm-checkbox').check()
  await page.getByTestId('cal-confirm-go').click()
  await expect(page.getByTestId('cal-verdict-card')).toContainText('自动标定完成', { timeout: 25_000 })
  await expect(page.getByTestId('cal-lidar3d-summary')).toContainText('已写入 lidars.json')
  await expect(page.getByTestId('cal-diff-list')).toContainText('delta_yaw_deg')
  await expect(page.getByTestId('cal-restart-banner')).toBeVisible()

  // 3. 返回空闲态，跑「货叉伸缩标定 (cal_fork)」并验证一键撤销快照
  await page.getByTestId('cal-done-btn').click()
  await page.getByTestId('cal-preset-fork').click()
  await page.getByTestId('cal-start-btn').click()
  await page.getByTestId('cal-confirm-checkbox').check()
  await page.getByTestId('cal-confirm-go').click()
  await expect(page.getByTestId('cal-verdict-card')).toContainText('自动标定完成', { timeout: 25_000 })
  await expect(page.getByTestId('cal-diff-list')).toContainText('Max_ForkDis')

  // 一键撤销恢复快照
  await page.getByTestId('cal-rollback-btn').click()
  await page.getByRole('button', { name: '确认恢复' }).click()
  await expect(page.getByTestId('cal-verdict-card')).toContainText('已撤销恢复', { timeout: 10_000 })

  // 4. 车载屏 Kiosk 视图验证：更多设置 -> 车辆标定 -> 2D 舞台与顶部状态栏返回完整渲染（无重复页内返回按钮）
  await page.getByTestId('cal-done-btn').click()
  await page.goto(`/?kiosk=${kioskToken()}#/hmi/settings`)
  await expect(page.getByRole('button', { name: '车辆标定' })).toBeVisible({ timeout: 15_000 })
  await page.getByRole('button', { name: '车辆标定' }).click()
  await expect(page).toHaveURL(/#\/hmi\/calibration/)
  await expect(page.getByTestId('hmi-calibration-page')).toBeVisible({ timeout: 10_000 })
  await expect(page.getByTestId('calibration-2d-stage')).toBeVisible()
  await expect(page.getByTestId('cal-hmi-back')).toHaveCount(0)
  await page.getByTestId('hmi-status-bar').getByRole('button', { name: '车辆标定' }).click()
  await expect(page).toHaveURL(/#\/hmi\/settings/)

  await request.post(`${MOCK_URL}/api/debug/calibration`, {
    data: { reset: true, step_ms: 900, auto_mode: true }
  })
})
