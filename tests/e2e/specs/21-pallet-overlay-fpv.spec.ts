import { expect, test } from '@playwright/test'
import { ensureSetupCompleted, pairViaUI, unlockSiteViaUI } from '../helpers'

const MOCK_BASE = 'http://127.0.0.1:8080'

test('用例21：地图栈板观测叠层、任务结束保留/手动清除与调试屏第一视角浮窗', async ({ page, request }) => {
  test.setTimeout(90_000)
  await ensureSetupCompleted(request)
  await request.post(`${MOCK_BASE}/api/debug/state`, {
    data: { alarm: 'normal', pose: [-11696, -624, 90], pallet_detect: null, omitPalletDetect: false }
  })

  try {
    await page.setViewportSize({ width: 1440, height: 900 })
    await pairViaUI(page)
    await unlockSiteViaUI(page, request)

    await expect(page.getByTestId('btn-pallet-fpv')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('pallet-diag-bar')).toHaveCount(0)

    // 1. 注入栈板识别活动状态（KF 融合 + 原始散点 + 参考线 + odom->map）
    await request.post(`${MOCK_BASE}/api/debug/state`, {
      data: {
        pallet_detect: {
          version: 101,
          active: true,
          source: 'get_pallet',
          stage: 'GotoForward',
          frame: 'map',
          source_frame: 'odom',
          filtered: true,
          sample_count: 10,
          need_frames: 10,
          pallet_width: 1000,
          pallet_length: 0,
          pose: { x: -11650, y: -2574, th: 91.5 },
          raw_pose: { x: -11642, y: -2568, th: 91.9 },
          raw_local: { x: -1950, y: 46, th: 1.5 },
          raw_samples: [
            { x: -11660, y: -2580, th: 91.1 },
            { x: -11642, y: -2568, th: 91.9 }
          ],
          ref_line: [
            { x: -11650, y: 120 },
            { x: -11650, y: -1400 }
          ],
          time_sync: {
            pose_diff_ms: -9,
            max_abs_pose_diff_ms: 24,
            cam_age_ms: 66,
            sync_reject_count: 0,
            sync_ok: true,
            threshold_ms: 300
          }
        }
      }
    })

    await expect(page.getByTestId('pallet-diag-bar')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('pallet-diag-bar')).toContainText('对准预备点')
    await expect(page.getByTestId('pallet-diag-bar')).toContainText('KF融合')
    await expect(page.getByTestId('pallet-diag-bar')).toContainText('1000×1200(默认)mm')
    await expect(page.getByTestId('pallet-alignment-readout')).toContainText('横偏')
    await expect(page.getByTestId('pallet-alignment-readout')).toContainText('航偏')
    await expect(page.getByTestId('pallet-time-sync-chip')).toContainText('时差 -9ms')
    await expect(page.getByTestId('pallet-time-sync-readout')).toContainText('峰值 24ms')
    await expect(page.getByTestId('pallet-time-sync-readout')).toContainText('延迟 66ms')
    await expect(page.getByTestId('btn-clear-pallet')).toBeVisible()

    // 2. 任务结束后保留标注（active=false, stage='Succeed'）
    await request.post(`${MOCK_BASE}/api/debug/state`, {
      data: {
        pallet_detect: {
          version: 102,
          active: false,
          source: 'get_pallet',
          stage: 'Succeed',
          frame: 'map',
          source_frame: 'odom',
          filtered: true,
          sample_count: 10,
          need_frames: 10,
          pallet_width: 1000,
          pallet_length: 0,
          pose: { x: -11650, y: -2574, th: 91.5 },
          raw_pose: { x: -11642, y: -2568, th: 91.9 },
          raw_local: { x: -1950, y: 46, th: 1.5 },
          raw_samples: [{ x: -11642, y: -2568, th: 91.9 }],
          ref_line: [
            { x: -11650, y: 120 },
            { x: -11650, y: -1400 }
          ]
        }
      }
    })
    await expect(page.getByTestId('pallet-diag-bar')).toContainText('已完成（保留）', { timeout: 10_000 })

    // 3. 手动点击「清除栈板」隐藏，再次推送更高版本后自动恢复显示
    await page.getByTestId('btn-clear-pallet').click()
    await expect(page.getByTestId('pallet-diag-bar')).toHaveCount(0)

    await request.post(`${MOCK_BASE}/api/debug/state`, {
      data: {
        pallet_detect: {
          version: 103,
          active: false,
          source: 'get_pallet',
          stage: 'Failed',
          frame: 'map',
          source_frame: 'odom',
          filtered: true,
          sample_count: 10,
          need_frames: 10,
          pallet_width: 1000,
          pallet_length: 1100,
          pose: { x: -11650, y: -2574, th: 91.5 },
          raw_local: { x: -1950, y: 46, th: 1.5 },
          time_sync: {
            pose_diff_ms: 420,
            max_abs_pose_diff_ms: 420,
            cam_age_ms: 95,
            sync_reject_count: 3,
            sync_ok: false,
            threshold_ms: 300
          }
        }
      }
    })
    await expect(page.getByTestId('pallet-diag-bar')).toContainText('识别/取货失败（保留）', { timeout: 10_000 })
    await expect(page.getByTestId('pallet-diag-bar')).toContainText('1000×1100mm')
    await expect(page.getByTestId('pallet-time-sync-chip')).toContainText('时差 +420ms')
    await expect(page.getByTestId('pallet-time-sync-readout')).toContainText('拒帧 3')

    // 4. 打开调试屏第一视角浮窗 → 开启预览 → 验证实时画面、时间同步与 RGB/深度切换 → 关闭
    await page.getByTestId('btn-pallet-fpv').click()
    await expect(page.getByTestId('pallet-fpv-panel')).toBeVisible({ timeout: 5_000 })
    await expect(page.getByTestId('fpv-time-sync-readout')).toContainText('位姿时差 +420ms')
    await expect(page.getByTestId('fpv-time-sync-readout')).toContainText('超限拒帧 3')
    await page.getByTestId('fpv-toggle-enable').click()

    const img = page.getByTestId('fpv-frame-img')
    await expect(img).toBeVisible({ timeout: 10_000 })
    await expect
      .poll(async () => img.evaluate((el: HTMLImageElement) => el.naturalWidth), { timeout: 10_000 })
      .toBeGreaterThan(100)

    // 验证方案 B：标定 3D 插齿引导线默认显示，且可经「引导线」开关隐藏/恢复
    await expect(page.getByTestId('fpv-calibrated-guides')).toBeVisible({ timeout: 5_000 })
    await page.getByTestId('fpv-toggle-guides').click()
    await expect(page.getByTestId('fpv-calibrated-guides')).toHaveCount(0)
    await page.getByTestId('fpv-toggle-guides').click()
    await expect(page.getByTestId('fpv-calibrated-guides')).toBeVisible()

    await page.getByTestId('fpv-mode-depth').click()
    await expect(page.getByTestId('fpv-mode-depth')).toHaveClass(/on/)
    await expect(page.getByTestId('pallet-fpv-panel')).toContainText('DEPTH')

    // 切到第三路「检测」调试图视图（带红框 YOLO 检测图 + 完整年月日时分秒 + 保留 3D 标定引导线）
    await page.getByTestId('fpv-mode-detect').click()
    await expect(page.getByTestId('fpv-mode-detect')).toHaveClass(/on/)
    await expect(page.getByTestId('pallet-fpv-panel')).toContainText('YOLO检测')
    await expect(page.getByTestId('pallet-fpv-panel')).toContainText(/\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}/)
    await expect(img).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('fpv-calibrated-guides')).toBeVisible()

    await page.getByTestId('fpv-close').click()
    await expect(page.getByTestId('pallet-fpv-panel')).toHaveCount(0)
  } finally {
    await request.post(`${MOCK_BASE}/api/debug/state`, {
      data: { pallet_detect: null, omitPalletDetect: false }
    })
  }
})
