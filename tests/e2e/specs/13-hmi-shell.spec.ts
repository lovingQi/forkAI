import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例13：车载屏外壳与急停横幅', async ({ page, request }) => {
  test.setTimeout(90_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })
  await expect(page.getByTestId('hmi-status-bar')).toBeVisible()
  await expect(page.getByRole('button', { name: '急停' })).toHaveCount(0)

  await request.post('http://127.0.0.1:8080/api/debug/state', { data: { alarm: 'estop' } })
  await expect(page.getByTestId('hmi-estop-banner')).toBeVisible()
  await request.post('http://127.0.0.1:8080/api/debug/state', { data: { alarm: 'normal' } })
  await expect(page.getByTestId('hmi-estop-banner')).toBeHidden()

  // 四向避障透传、并发优先级与老车端缺省降级（无需刷新页面）
  try {
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'front', omitTruckState: false }
    })
    await expect(page.getByTestId('hmi-home-state')).toContainText('前向避障')
    await expect(page.getByTestId('hmi-home-alarm')).toContainText('前向避障')
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('车头前方有障碍物')

    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'back', omitTruckState: false }
    })
    await expect(page.getByTestId('hmi-home-state')).toContainText('后向避障')
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('货叉后方有障碍物')

    // lost 与 front 并发：定位丢失优先级高于避障，全屏口径一致
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'lost', truck_state: 'front', omitTruckState: false }
    })
    await expect(page.getByTestId('hmi-home-state')).toContainText('定位丢失')
    await expect(page.getByTestId('hmi-home-alarm')).toContainText('定位丢失')
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('定位已丢失')

    // 老车端缺省 truck_state 时必须清除残留 front，降级为整车避障受阻
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'stuck', truck_state: 'none', omitTruckState: true }
    })
    await expect(page.getByTestId('hmi-home-state')).toContainText('避障受阻')
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('检测到周边障碍物')

    // 老车端恢复正常（仍缺省 truck_state）时彻底清空告警
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { alarm: 'normal', truck_state: 'none', omitTruckState: true }
    })
    await expect(page.getByTestId('hmi-home-alarm')).toContainText('正常')
    await expect(page.getByTestId('hmi-home-coaching')).toHaveCount(0)

    // 首页宽幅车速/舵轮仪表盘、Stop,Stopped 汉化、千分制定位分格式化与可点击当前地图条
    await expect(page.getByTestId('hmi-drive-cluster')).toBeVisible()
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: {
        mode: 'Stop',
        substatus: 'Stopped',
        score: 940,
        vel: [650, 0, 0.25],
        steer_angle: 28.5,
        wheel_speed: 650,
        omitSteer: false
      }
    })
    await expect(page.getByTestId('hmi-home-state')).toContainText('待命就绪')
    await expect(page.getByTestId('hmi-statusbar-loc')).toContainText('定位成功')
    await expect(page.getByTestId('hmi-speed-gauge')).toContainText('0.65')
    await expect(page.getByTestId('hmi-speed-gauge')).toContainText('前进')
    await expect(page.getByTestId('hmi-steer-gauge')).toContainText('28.5')
    await expect(page.getByTestId('hmi-steer-gauge')).toContainText('左转')

    // 右转（负角）与倒车（负速，带负号）及低定位分（520/1000=52%）告警
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { score: 520, vel: [-400, 0, -0.2], steer_angle: -19.0, wheel_speed: -400, omitSteer: false }
    })
    await expect(page.getByTestId('hmi-statusbar-loc')).toContainText('定位分偏低')
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('52%')
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('匹配分偏低')
    await expect(page.getByTestId('hmi-speed-gauge')).toContainText('-0.40')
    await expect(page.getByTestId('hmi-speed-gauge')).toContainText('倒车')
    await expect(page.getByTestId('hmi-steer-gauge')).toContainText('19.0')
    await expect(page.getByTestId('hmi-steer-gauge')).toContainText('右转')

    // 老车端缺省 steer_angle 时降级显示 -- / 未上报
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { score: 0.98, vel: [0, 0, 0], omitSteer: true }
    })
    await expect(page.getByTestId('hmi-statusbar-loc')).toContainText('定位成功')
    await expect(page.getByTestId('hmi-steer-gauge')).toContainText('--')
    await expect(page.getByTestId('hmi-steer-gauge')).toContainText('未上报')

    // 手自动状态展示（首页红框位徽章、引导条、子页顶栏手动告警胶囊及老车端 input[22] 兜底）
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { auto_mode: true, omitAutoMode: false, input: [] }
    })
    await expect(page.getByTestId('hmi-home-auto-mode')).toContainText('自动模式')

    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { auto_mode: false, omitAutoMode: false, input: [] }
    })
    await expect(page.getByTestId('hmi-home-auto-mode')).toContainText('手动模式')
    await expect(page.getByTestId('hmi-home-coaching')).toContainText('当前处于手动模式')

    // 切入子页（地图管理）后顶栏应显示醒目「手动模式」胶囊
    await page.getByTestId('hmi-home-map').click()
    await expect(page.getByTestId('hmi-maps')).toBeVisible({ timeout: 10_000 })
    await expect(page.getByTestId('hmi-statusbar-manual')).toContainText('手动模式')

    // 老车端缺省 auto_mode 时，input[22]=1 仍识别为手动模式，input[22]=0 恢复自动模式（子页顶栏胶囊消失）
    const inpManual = Array(32).fill(0)
    inpManual[22] = 1
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { auto_mode: true, omitAutoMode: true, input: inpManual }
    })
    await expect(page.getByTestId('hmi-statusbar-manual')).toBeVisible()

    const inpAuto = Array(32).fill(0)
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: { auto_mode: true, omitAutoMode: true, input: inpAuto }
    })
    await expect(page.getByTestId('hmi-statusbar-manual')).toHaveCount(0)
  } finally {
    await request.post('http://127.0.0.1:8080/api/debug/state', {
      data: {
        mode: 'Idle',
        substatus: 'Idle',
        score: 0.98,
        vel: [0, 0, 0],
        steer_angle: 0,
        wheel_speed: 0,
        omitSteer: false,
        alarm: 'normal',
        truck_state: 'none',
        omitTruckState: false,
        auto_mode: true,
        omitAutoMode: false,
        input: []
      }
    })
  }
})
