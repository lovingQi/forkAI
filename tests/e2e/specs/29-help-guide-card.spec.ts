import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, kioskToken, pairViaUI, releaseEstopViaKiosk } from '../helpers'

const MOCK_HELP_GUIDE = {
  id: 'mapping',
  title: '2D / 3D 在线建图与地图编辑',
  question: '去哪建图',
  summary: '进入地图管理选择2D或3D建图模式，遥控绕场扫完即可保存地图。',
  steps: [
    '1. 入口位置：后台调试屏左侧「地图管理」，或车载屏「更多设置 → 地图管理」。',
    '2. 先解锁现场锁，再选择 2D 或 3D 建图模式启动。',
    '3. 遥控叉车平稳绕行采集环境后保存，并编辑点位别名与取放货工艺参数。'
  ],
  liveTip: '当前尚未解锁现场，动车前请先说解锁现场。',
  safeExamples: ['电量多少', '有哪些点位', '定位怎么样'],
  voiceExamples: ['解锁现场', '去p1'],
  relatedTopics: [
    { id: 'quickstart', label: '新手快速上手总览', prompt: '第一次用这台车怎么开始' },
    { id: 'calibration', label: '车辆自动标定（底盘、激光与货叉）', prompt: '怎么自动标定' }
  ],
  usedLlm: false
}

test('用例29a：后台调试屏「使用帮助」目录与操作引导卡（含一键只读试问）', async ({ page, request }) => {
  await ensureSetupCompleted(request)
  await pairViaUI(page)

  // 拦截 QUERY_HELP 文本请求返回结构化 helpGuide，真实只读查询（如「电量多少」）放行到后端
  await page.route('**/api/voice/text', async (route) => {
    const body = route.request().postDataJSON() as { text?: string } | null
    if (body?.text && /建图|怎么|使用/.test(body.text)) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          succeed: true,
          intent: { name: 'QUERY_HELP', slots: { topic: '建图' }, rawText: body.text },
          utterance: MOCK_HELP_GUIDE.steps.join('\n'),
          ttsText: MOCK_HELP_GUIDE.summary,
          target: 'device',
          helpGuide: MOCK_HELP_GUIDE
        })
      })
      return
    }
    await route.continue()
  })

  // 1) 点击「使用帮助」打开全部 18 项功能主题目录
  await page.getByTestId('web-help-btn').click()
  const card = page.getByTestId('help-guide-card')
  await expect(card).toBeVisible()
  await expect(card.getByText('系统全功能语音引导')).toBeVisible()
  await expect(card.getByRole('button', { name: /2D \/ 3D 在线建图与地图编辑/ })).toBeVisible()

  // 2) 点击主题进入分步操作引导详卡
  await card.getByRole('button', { name: /2D \/ 3D 在线建图与地图编辑/ }).click()
  await expect(card.getByText('2D / 3D 在线建图与地图编辑')).toBeVisible()
  await expect(page.getByTestId('help-guide-live-tip')).toContainText('尚未解锁现场')
  await expect(page.getByTestId('help-guide-steps').locator('li')).toHaveCount(3)

  // 3) 点击只读安全一键试问按钮「电量多少」→ 真正走后端返回实时电量
  await card.getByTestId('help-guide-safe-chip').filter({ hasText: '电量多少' }).click()
  await expect(page.locator('.voice-bar .utter')).toContainText('电量百分之', { timeout: 10_000 })

  // 4) 关闭操作引导卡
  await page.getByTestId('help-guide-close').click()
  await expect(card).toBeHidden()
})

test('用例29b：车载屏语音浮层新手入口与大字操作引导卡（关闭语音层后首页浮窗保留）', async ({ page, request }) => {
  test.setTimeout(60_000)
  await page.setViewportSize({ width: 1280, height: 800 })
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)

  await page.route('**/api/voice/text', async (route) => {
    const body = route.request().postDataJSON() as { text?: string } | null
    if (body?.text && /建图|怎么|使用/.test(body.text)) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          succeed: true,
          intent: { name: 'QUERY_HELP', slots: { topic: '建图' }, rawText: body.text },
          utterance: MOCK_HELP_GUIDE.steps.join('\n'),
          ttsText: MOCK_HELP_GUIDE.summary,
          target: 'device',
          helpGuide: MOCK_HELP_GUIDE
        })
      })
      return
    }
    await route.continue()
  })

  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })

  // 1) 打开麦克风语音层，展示新手快捷引导胶囊
  await page.getByRole('button', { name: '麦克风' }).click()
  await expect(page.getByTestId('hmi-voice')).toBeVisible()
  const starters = page.getByTestId('hmi-help-starters')
  await expect(starters).toBeVisible()
  await starters.getByRole('button', { name: '去哪建图？' }).click()

  // 2) 语音层内联展示 HMI 大字操作引导卡
  const hmiCard = page.getByTestId('hmi-help-guide-card')
  await expect(hmiCard).toBeVisible()
  await expect(hmiCard.getByText('2D / 3D 在线建图与地图编辑')).toBeVisible()
  await expect(page.getByTestId('hmi-help-guide-tip')).toContainText('尚未解锁现场')

  // 3) 关闭语音层后，首页底部浮窗保留显示方便边看边操作，再点关闭收起
  await page.getByTestId('hmi-voice').getByRole('button', { name: '关闭', exact: true }).click()
  await expect(page.getByTestId('hmi-voice')).toBeHidden()
  await expect(hmiCard).toBeVisible()
  await page.getByTestId('hmi-help-guide-close').click()
  await expect(hmiCard).toBeHidden()
})
