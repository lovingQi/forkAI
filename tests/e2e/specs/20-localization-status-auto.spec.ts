import { expect, test } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, pairViaUI, unlockSiteViaUI } from '../helpers'

const MOCK_BASE = 'http://127.0.0.1:8080'

test('用例20：定位状态正常简显/异常展开（后台调试屏+车载屏）、一键自动定位闭环与对称歧义预览确认', async ({ page, request }) => {
  test.setTimeout(120_000)
  await ensureSetupCompleted(request)

  await request.post(`${MOCK_BASE}/api/control/map_mode`, { data: { mode: '3d' } })
  // 先以 available=false 启动，验证“从未成功查询”显示「暂无成功记录」且绝不伪造时间戳或 ERROR
  await request.post(`${MOCK_BASE}/api/debug/loc3d`, {
    data: { reset: true, available: false, phase_name: 'TRACKING', detail: 'service not ready' }
  })
  await request.post(`${MOCK_BASE}/api/debug/state`, {
    data: { alarm: 'normal', score: 0.96, true_pose: null, pose: [-11696, -624, 90] }
  })

  try {
    // ---- 1. 后台调试界面（/）----
    await page.setViewportSize({ width: 1440, height: 900 })
    await pairViaUI(page)
    await unlockSiteViaUI(page, request)
    await expect(page.getByTestId('status-localization')).toBeVisible({ timeout: 10_000 })

    // 1a. 从未成功查询 -> 必须显示「定位状态未知」+「暂无成功记录」，无 ERROR，一键按钮禁用
    await expect(page.getByTestId('status-localization')).toHaveText('定位状态未知', { timeout: 10_000 })
    await expect(page.getByTestId('status-localization-detail')).toContainText('暂无成功记录')
    await expect(page.getByTestId('status-localization-detail')).not.toContainText('ERROR')
    await expect(page.getByTestId('btn-auto-localize')).toBeDisabled()

    // 1b. 恢复 TRACKING 且健康 -> 仅简显「定位成功」，不展开异常详情
    await request.post(`${MOCK_BASE}/api/debug/loc3d`, { data: { reset: true } })
    await expect(page.getByTestId('status-localization')).toHaveText('定位成功', { timeout: 10_000 })
    await expect(page.getByTestId('status-localization-detail')).toHaveCount(0)
    await expect(page.getByTestId('canvas-loc-status')).toContainText('定位成功')
    await expect(page.getByTestId('canvas-loc-anomaly')).toHaveCount(0)

    // 1c. LOADING_MAP 与 INITIALIZING -> 简显「定位中」，不展开异常详情；LOADING_MAP 禁一键定位
    await request.post(`${MOCK_BASE}/api/debug/loc3d`, {
      data: { available: true, phase_name: 'LOADING_MAP', map_loading: true, detail: 'loading cloud' }
    })
    await expect(page.getByTestId('status-localization')).toHaveText('定位中', { timeout: 10_000 })
    await expect(page.getByTestId('status-localization-detail')).toHaveCount(0)
    await expect(page.getByTestId('btn-auto-localize')).toBeDisabled()

    await request.post(`${MOCK_BASE}/api/debug/loc3d`, {
      data: { available: true, phase_name: 'INITIALIZING', map_loading: false, health_available: false, detail: 'waiting output' }
    })
    await expect(page.getByTestId('status-localization')).toHaveText('定位中', { timeout: 10_000 })
    await expect(page.getByTestId('status-localization-detail')).toHaveCount(0)

    // 1d. WAITING_SENSORS 与 WAITING_MAP -> 展开具体阶段与说明
    await request.post(`${MOCK_BASE}/api/debug/loc3d`, {
      data: { available: true, phase_name: 'WAITING_SENSORS', map_ready: true, detail: 'no scan' }
    })
    await expect(page.getByTestId('status-localization')).toHaveText('等待传感器', { timeout: 10_000 })
    await expect(page.getByTestId('status-localization-detail')).toContainText('WAITING_SENSORS')
    await expect(page.getByTestId('btn-auto-localize')).toBeDisabled()

    // 1e. 曾成功后再次服务不可用 -> 必须显示「定位状态未知」+ HH:MM:SS 上次成功查询时间
    await request.post(`${MOCK_BASE}/api/debug/loc3d`, {
      data: { available: false, phase_name: 'TRACKING', detail: 'service lost' }
    })
    await expect(page.getByTestId('status-localization')).toHaveText('定位状态未知', { timeout: 10_000 })
    await expect(page.getByTestId('status-localization-detail')).toContainText(/上次成功查询：\d{2}:\d{2}:\d{2}/)
    await expect(page.getByTestId('status-localization-detail')).not.toContainText('ERROR')

    // 1f. 节点返回 phase=100 (ERROR) -> 展开具体阶段与 detail，一键自动定位禁用
    await request.post(`${MOCK_BASE}/api/debug/loc3d`, {
      data: { available: true, phase_name: 'ERROR', detail: 'lidar timestamp jump' }
    })
    await expect(page.getByTestId('status-localization')).toHaveText('定位异常', { timeout: 10_000 })
    await expect(page.getByTestId('status-localization-detail')).toContainText('定位异常 (ERROR)')
    await expect(page.getByTestId('status-localization-detail')).toContainText('lidar timestamp jump')
    await expect(page.getByTestId('btn-auto-localize')).toBeDisabled()

    // 1g. TRACKING 但 health_available=false -> 展开诊断超时降级说明
    await request.post(`${MOCK_BASE}/api/debug/loc3d`, {
      data: { available: true, phase_name: 'TRACKING', health_available: false, detail: 'diagnostics stale' }
    })
    await expect(page.getByTestId('status-localization')).toHaveText('定位诊断异常', { timeout: 10_000 })
    await expect(page.getByTestId('status-localization-detail')).toContainText('health_available=false')

    // 1h. 后台调试屏：对称歧义预览 -> 切换候选 -> 人工确认闭环（通过 route 强制 mode="preview" 走真实后端匹配+确认接口）
    await request.post(`${MOCK_BASE}/api/debug/loc3d`, {
      data: { available: true, phase_name: 'WAITING_INITIAL_POSE', map_ready: true, initialized: false, health_available: false, detail: 'map ready, waiting initial pose' }
    })
    await request.post(`${MOCK_BASE}/api/debug/state`, {
      data: { true_pose: [-11696, -624, 90], pose: [-7200, -3400, -47], score: 0 }
    })
    await expect(page.getByTestId('status-localization')).toHaveText('等待初始位姿', { timeout: 10_000 })
    await expect(page.getByTestId('canvas-loc-anomaly')).toBeVisible({ timeout: 10_000 })

    // 拦截第一次 /api/hmi/localize/auto 将 mode 改为 preview，验证真实后端返回候选与预览确认条
    await page.route('**/api/hmi/localize/auto', async (route) => {
      const req = route.request()
      if (req.method() === 'POST') {
        await route.continue({ postData: JSON.stringify({ mode: 'preview' }) })
      } else {
        await route.continue()
      }
    }, { times: 1 })
    await page.getByTestId('btn-auto-localize').click()
    await expect(page.getByTestId('auto-localize-preview-bar')).toBeVisible({ timeout: 15_000 })
    await expect(page.getByTestId('auto-cand-1')).toBeVisible()
    await page.getByTestId('auto-cand-1').click()
    await page.getByTestId('auto-cand-0').click()
    await page.getByTestId('btn-auto-localize-confirm').click()
    await expect(page.getByTestId('auto-localize-preview-bar')).toHaveCount(0, { timeout: 20_000 })
    await expect(page.getByTestId('status-localization')).toHaveText('定位成功', { timeout: 15_000 })
    await expect(page.getByTestId('status-localization-detail')).toHaveCount(0)

    // 1i. 后台调试屏：高置信一键自动定位全自动闭环
    await request.post(`${MOCK_BASE}/api/debug/loc3d`, {
      data: { available: true, phase_name: 'WAITING_INITIAL_POSE', map_ready: true, initialized: false, health_available: false, detail: 'waiting pose' }
    })
    await request.post(`${MOCK_BASE}/api/debug/state`, {
      data: { true_pose: [-11696, -624, 90], pose: [-8500, -2900, -15], score: 0 }
    })
    await expect(page.getByTestId('status-localization')).toHaveText('等待初始位姿', { timeout: 10_000 })
    await page.getByTestId('btn-auto-localize').click()
    await expect(page.getByTestId('status-localization')).toHaveText('定位成功', { timeout: 20_000 })
    await expect(page.getByTestId('canvas-loc-anomaly')).toHaveCount(0)

    // ---- 2. 车载屏 HMI（/?kiosk=...）----
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
    await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 15_000 })

    // 2a. 正常态 -> 顶栏仅简显「定位成功」，首页无异常引导条
    await expect(page.getByTestId('hmi-statusbar-loc')).toContainText('定位成功', { timeout: 10_000 })
    await expect(page.getByTestId('hmi-home-coaching')).toHaveCount(0)

    // 2b. 手动模式下仍清晰展示定位异常与「一键自动定位」按钮（不被手动模式提示遮蔽），并验证预览→切换候选→确认闭环
    await request.post(`${MOCK_BASE}/api/debug/loc3d`, {
      data: { available: true, phase_name: 'WAITING_INITIAL_POSE', map_ready: true, initialized: false, health_available: false, detail: 'waiting initial pose after switch' }
    })
    await request.post(`${MOCK_BASE}/api/debug/state`, {
      data: { auto_mode: false, true_pose: [-11696, -624, 90], pose: [-8000, -2800, 12], score: 0 }
    })
    await expect(page.getByTestId('hmi-statusbar-loc')).toContainText('等待初始位姿', { timeout: 10_000 })
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('等待初始位姿')
    await expect(page.getByTestId('hmi-home-auto-localize')).toBeVisible()

    // 验证车载屏预览画布 + 候选切换 + 人工确认闭环
    await page.route('**/api/hmi/localize/auto', async (route) => {
      if (route.request().method() === 'POST') {
        await route.continue({ postData: JSON.stringify({ mode: 'preview' }) })
      } else {
        await route.continue()
      }
    }, { times: 1 })
    await page.getByTestId('hmi-home-auto-localize').click()
    await expect(page.getByTestId('hmi-auto-localize-modal')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('hmi-auto-loc-preview')).toBeVisible({ timeout: 15_000 })
    await page.getByTestId('hmi-auto-cand-1').click()
    await page.getByTestId('hmi-auto-cand-0').click()
    await page.getByTestId('hmi-auto-loc-confirm').click()
    await expect(page.getByTestId('hmi-auto-loc-feedback')).toContainText('自动定位成功', { timeout: 20_000 })
    await expect(page.getByTestId('hmi-statusbar-loc')).toContainText('定位成功', { timeout: 10_000 })
    await page.getByTestId('hmi-auto-loc-close').click()
    await expect(page.getByTestId('hmi-auto-localize-modal')).toHaveCount(0)
  } finally {
    await request.post(`${MOCK_BASE}/api/debug/loc3d`, { data: { reset: true } }).catch(() => {})
    await request.post(`${MOCK_BASE}/api/debug/state`, {
      data: { auto_mode: true, alarm: 'normal', score: 0.98, true_pose: null, pose: [-11696, -624, 90] }
    }).catch(() => {})
    await request.post(`${MOCK_BASE}/api/control/map_mode`, { data: { mode: '2d' } }).catch(() => {})
  }
})
