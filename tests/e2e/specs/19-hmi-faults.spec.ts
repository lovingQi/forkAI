import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

const MOCK = 'http://127.0.0.1:8080'

test('用例19：车载屏故障抽屉、任务失败留屏卡与记录/诊断联动', async ({ page, request }) => {
  test.setTimeout(150_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await request.post(`${MOCK}/api/debug/state`, {
    data: { alarm: 'normal', truck_state: 'none', clearFaults: true }
  })

  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })

  const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
  const authHeaders = { Authorization: `Bearer ${token}` }
  const createdFlows: string[] = []

  try {
    // 1. 注入运行态传感器超时 + ucore 硬件故障：首页告警卡、引导条与顶栏故障胶囊联动
    await request.post(`${MOCK}/api/debug/state`, {
      data: {
        alarm: 'normal',
        truck_state: 'none',
        active_faults: [
          { code: 'ERROR0502', source: 'runtime', level: 2, detail: '机器人主激光数据超时，请检查或关机重启' },
          { code: 'E2310', source: 'ucore', level: 2, detail: 'Overcurrent Error.' }
        ]
      }
    })
    await expect(page.getByTestId('hmi-home-alarm')).toContainText('驱动器过流故障', { timeout: 8_000 })
    await expect(page.getByTestId('hmi-home-alarm')).toContainText('E2310')
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('E2310')
    await expect(page.getByTestId('hmi-statusbar-faults')).toContainText('故障 2')

    // 长报错文案不得挤压手自动/空满载胶囊换行变形，状态胶囊应单行省略且不重叠
    await request.post(`${MOCK}/api/debug/state`, {
      data: {
        alarm: 'normal',
        truck_state: 'none',
        auto_mode: true,
        omitAutoMode: false,
        omitLoadState: false,
        active_faults: [
          { code: 'ERROR0508', source: 'runtime', level: 2, detail: '激光与地图不匹配，定位丢失' }
        ]
      }
    })
    await expect(page.getByTestId('hmi-home-state')).toContainText('ERROR0508', { timeout: 8_000 })
    const headLayout = await page.evaluate(() => {
      const state = document.querySelector('[data-testid="hmi-home-state"]') as HTMLElement | null
      const auto = document.querySelector('[data-testid="hmi-home-auto-mode"]') as HTMLElement | null
      const load = document.querySelector('[data-testid="hmi-home-load"]') as HTMLElement | null
      if (!state || !auto || !load) return null
      const autoSpan = auto.querySelector('span')
      const loadSpan = load.querySelector('span')
      const sr = state.getBoundingClientRect()
      const ar = auto.getBoundingClientRect()
      const lr = load.getBoundingClientRect()
      return {
        stateRight: sr.right,
        autoLeft: ar.left,
        autoRight: ar.right,
        loadLeft: lr.left,
        autoTextHeight: autoSpan ? autoSpan.getBoundingClientRect().height : 0,
        loadTextHeight: loadSpan ? loadSpan.getBoundingClientRect().height : 0,
        autoHeight: ar.height,
        loadHeight: lr.height
      }
    })
    expect(headLayout).not.toBeNull()
    expect(headLayout!.stateRight).toBeLessThanOrEqual(headLayout!.autoLeft + 1)
    expect(headLayout!.autoRight).toBeLessThanOrEqual(headLayout!.loadLeft + 1)
    expect(headLayout!.autoTextHeight).toBeLessThanOrEqual(headLayout!.autoHeight)
    expect(headLayout!.loadTextHeight).toBeLessThanOrEqual(headLayout!.loadHeight)

    // 恢复双故障状态继续验证故障抽屉
    await request.post(`${MOCK}/api/debug/state`, {
      data: {
        alarm: 'normal',
        truck_state: 'none',
        active_faults: [
          { code: 'ERROR0502', source: 'runtime', level: 2, detail: '机器人主激光数据超时，请检查或关机重启' },
          { code: 'E2310', source: 'ucore', level: 2, detail: 'Overcurrent Error.' }
        ]
      }
    })
    await expect(page.getByTestId('hmi-statusbar-faults')).toContainText('故障 2', { timeout: 8_000 })

    // 点击顶栏故障胶囊打开故障抽屉，核对双故障中文名与排查建议
    await page.getByTestId('hmi-statusbar-faults').click()
    await expect(page.getByTestId('hmi-fault-drawer')).toBeVisible()
    await expect(page.getByTestId('hmi-fault-drawer')).toContainText('ERROR0502')
    await expect(page.getByTestId('hmi-fault-drawer')).toContainText('主激光数据超时')
    await expect(page.getByTestId('hmi-fault-drawer')).toContainText('E2310')
    await expect(page.getByTestId('hmi-fault-drawer')).toContainText('驱动器过流故障')

    // 1b. 打开故障抽屉期间启动任务流：抽屉必须自动收起，运行面板原地切为双栏故障警示（应用部 P1-2）
    const waitCreated = await request.post('/api/flows', {
      headers: authHeaders,
      data: { name: '故障抽屉运行隔离演练', nodes: [{ id: 'n1', type: 'wait', params: { time: 30 } }], edges: [] }
    })
    expect(waitCreated.ok()).toBeTruthy()
    const { id: waitFlowId } = await waitCreated.json()
    createdFlows.push(waitFlowId)
    await request.post(`/api/flows/${waitFlowId}/start`, { headers: authHeaders })
    await expect(page.getByTestId('hmi-running')).toBeVisible({ timeout: 8_000 })
    await expect(page.getByTestId('hmi-fault-drawer')).toBeHidden()
    await expect(page.getByTestId('hmi-running-alert')).toBeVisible({ timeout: 8_000 })
    await expect(page.getByTestId('hmi-running-alert')).toContainText('E2310')
    await request.post('/api/flow-engine/cancel', { headers: authHeaders })
    await expect(page.getByTestId('hmi-running')).toBeHidden({ timeout: 8_000 })

    // 1c. 老车端缺省 faults 降级：顶栏故障胶囊清零、首页恢复正常
    await request.post(`${MOCK}/api/debug/state`, { data: { omitFaults: true, alarm: 'normal', truck_state: 'none' } })
    await expect(page.getByTestId('hmi-home-alarm')).toContainText('正常', { timeout: 8_000 })
    await expect(page.getByTestId('hmi-statusbar-faults')).toBeHidden()
    await request.post(`${MOCK}/api/debug/state`, { data: { clearFaults: true, alarm: 'normal', truck_state: 'none' } })

    // 2. 下发取栈板失败任务（ERROR1016）：验证执行中→失败留屏卡→急停优先级更高→刷新保持→抽屉跳转自动消弹窗
    const flowName = `取栈板故障演练${Date.now() % 10000}`
    const created = await request.post('/api/flows', {
      headers: authHeaders,
      data: {
        name: flowName,
        nodes: [
          {
            id: 'n1',
            type: 'get_pallet',
            params: {
              mock_fail: true,
              mock_error_code: 'ERROR1016',
              mock_error_detail: '相机无法识别到栈板'
            }
          }
        ],
        edges: []
      }
    })
    expect(created.ok()).toBeTruthy()
    const { id: flowId } = await created.json()
    createdFlows.push(flowId)
    const started = await request.post(`/api/flows/${flowId}/start`, { headers: authHeaders })
    expect(started.ok()).toBeTruthy()

    await expect(page.getByTestId('hmi-running')).toBeVisible({ timeout: 8_000 })
    await expect(page.getByTestId('hmi-task-failure-modal')).toBeVisible({ timeout: 15_000 })
    await expect(page.getByTestId('hmi-failure-code')).toContainText('ERROR1016')
    await expect(page.getByTestId('hmi-failure-title')).toContainText('相机无法识别到栈板')
    await expect(page.getByTestId('hmi-failure-suggestion')).toContainText('栈板')

    // 急停横幅层级必须高于失败留屏卡
    await request.post(`${MOCK}/api/debug/state`, { data: { alarm: 'estop', motor: false } })
    await expect(page.getByTestId('hmi-estop-banner')).toBeVisible({ timeout: 8_000 })
    const zCheck = await page.evaluate(() => {
      const estop = document.querySelector('[data-testid="hmi-estop-banner"]')
      const modal = document.querySelector('[data-testid="hmi-task-failure-modal"]')
      const ze = estop ? Number(getComputedStyle(estop).zIndex) : 0
      const zm = modal ? Number(getComputedStyle(modal).zIndex) : 0
      return ze > zm
    })
    expect(zCheck).toBeTruthy()
    await request.post(`${MOCK}/api/debug/state`, { data: { alarm: 'normal', motor: true } })
    await expect(page.getByTestId('hmi-estop-banner')).toBeHidden({ timeout: 8_000 })

    // 急停解除后失败卡仍在，未确认前刷新页面仍自动留屏
    await expect(page.getByTestId('hmi-task-failure-modal')).toBeVisible()
    await page.reload()
    await expect(page.getByTestId('hmi-task-failure-modal')).toBeVisible({ timeout: 10_000 })

    // 从失败留屏卡打开故障抽屉 → 点击「查看任务记录」应同步关闭留屏卡且目标页不被遮挡（应用部 P1-1）
    await page.getByTestId('hmi-failure-open-faults').click()
    await expect(page.getByTestId('hmi-fault-drawer')).toBeVisible()
    const ackReq = page.waitForRequest((req) => req.method() === 'POST' && req.url().includes('/api/flow-engine/ack-failure'))
    await page.getByTestId('hmi-fault-drawer').getByRole('button', { name: '查看任务记录' }).click()
    await ackReq
    await expect(page.getByTestId('hmi-fault-drawer')).toBeHidden()
    await expect(page.getByTestId('hmi-task-failure-modal')).toBeHidden()

    // 3. 任务记录页显示失败原因，点击展开完整排查建议；刷新后已确认留屏卡不再复现
    const card = page.locator('.card', { hasText: flowName }).first()
    await expect(card).toBeVisible({ timeout: 10_000 })
    await expect(card.getByTestId('hmi-history-fail-reason')).toContainText('ERROR1016')
    await expect(card.getByTestId('hmi-history-fail-reason')).toContainText('相机无法识别到栈板')
    await card.click()
    await expect(card.getByTestId('hmi-history-fail-detail')).toBeVisible()
    await expect(card.getByTestId('hmi-history-fail-detail')).toContainText('排查建议')

    await page.reload()
    await expect(page.getByTestId('hmi-task-failure-modal')).toBeHidden()

    // 4. 更多设置 → 诊断页可见未复位任务错误与最近任务失败
    await page.getByRole('button', { name: '任务记录' }).click()
    await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 10_000 })
    await page.getByRole('button', { name: '更多设置' }).click()
    await page.getByRole('button', { name: '诊断', exact: true }).click()
    await expect(page.getByTestId('hmi-diag-faults')).toContainText('ERROR1016')
    await expect(page.getByTestId('hmi-diag-faults')).toContainText('相机无法识别到栈板')

    // 5. 启动新任务并完成后，旧的 lastFlowFailure 自动清空（应用部 P1-3）
    await request.post(`${MOCK}/api/debug/state`, { data: { clearFaults: true, alarm: 'normal', truck_state: 'none' } })
    await request.post(`/api/flows/${waitFlowId}/start`, { headers: authHeaders })
    await expect(page.getByTestId('hmi-running')).toBeVisible({ timeout: 8_000 })
    await request.post('/api/flow-engine/cancel', { headers: authHeaders })
    await expect(page.getByTestId('hmi-running')).toBeHidden({ timeout: 8_000 })
    await expect(page.getByTestId('hmi-diag-faults')).toContainText('当前无车端错误码或活跃故障', { timeout: 8_000 })
  } finally {
    await request.post('/api/flow-engine/ack-failure', { headers: authHeaders }).catch(() => {})
    for (const fid of createdFlows) {
      await request.delete(`/api/flows/${fid}`, { headers: authHeaders }).catch(() => {})
    }
    await request.post(`${MOCK}/api/debug/state`, {
      data: { alarm: 'normal', truck_state: 'none', motor: true, clearFaults: true }
    })
  }
})
