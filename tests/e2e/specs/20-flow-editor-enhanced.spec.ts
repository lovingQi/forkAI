import { test, expect, Page } from '@playwright/test'
import { pairViaUI, unlockSiteViaUI, ensureSetupCompleted, kioskToken, releaseEstopViaKiosk } from '../helpers'

async function connectNodes(page: Page, fromIdx: number, toIdx: number) {
  const from = page.locator('.task-node').nth(fromIdx).locator('.vue-flow__handle-right')
  const to = page.locator('.task-node').nth(toIdx).locator('.vue-flow__handle-left')
  const fb = await from.boundingBox()
  const tb = await to.boundingBox()
  if (!fb || !tb) throw new Error('handle 不可见')
  await page.mouse.move(fb.x + fb.width / 2, fb.y + fb.height / 2)
  await page.mouse.down()
  await page.mouse.move(tb.x + tb.width / 2, tb.y + tb.height / 2, { steps: 12 })
  await page.mouse.up()
}

test('用例20：任务流插齿伸缩、连线删除、拖拽插入与首尾循环', async ({ page, request }) => {
  test.setTimeout(120_000)
  await ensureSetupCompleted(request)
  await pairViaUI(page)
  await unlockSiteViaUI(page, request)

  const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
  const cleanupNames = ['E2E循环插齿流程', 'E2E循环插齿流程-副本']
  const listR = await request.get('http://127.0.0.1:19000/api/flows', {
    headers: { Authorization: `Bearer ${token}` }
  })
  for (const f of (await listR.json()).flows || []) {
    if (cleanupNames.includes(f.name)) {
      await request.delete(`http://127.0.0.1:19000/api/flows/${f.id}`, {
        headers: { Authorization: `Bearer ${token}` }
      })
    }
  }

  await page.getByRole('link', { name: '任务编排' }).click()
  await expect(page).toHaveURL(/#\/flow/)

  // 1. 添加「插齿伸缩」节点，校验英文键名保留且悬浮展示中文说明，点击快捷预设
  await page.locator('.palette').getByRole('button', { name: '插齿伸缩' }).click()
  const posKey = page.locator('.node-panel .key-hover', { hasText: 'pos' }).first()
  await expect(posKey).toBeVisible()
  await posKey.hover()
  await expect(page.locator('.el-popper', { hasText: '目标伸缩距离' }).first()).toBeVisible()
  await page.locator('.node-panel').getByRole('button', { name: /全缩 0/ }).click()
  await expect(page.locator('.task-node').first()).toContainText('pos=0mm')

  // 2. 自动串联添加第 2 个节点（停留等待），并验证连线自动生成
  await page.locator('.palette').getByRole('button', { name: '停留等待' }).click()
  await expect(page.locator('.task-node')).toHaveCount(2)
  await expect(page.locator('.vue-flow__edge')).toHaveCount(1)
  const timeInput = page.locator('.node-panel .el-form-item', { hasText: 'time' }).first().locator('input').first()
  await timeInput.fill('1')
  await timeInput.blur()

  // 3. 测试删除连线按钮 × + 撤销恢复
  await page.locator('.flow-edge-label .del-btn').first().click()
  await expect(page.locator('.vue-flow__edge')).toHaveCount(0)
  await page.locator('.topbar').getByRole('button', { name: '撤销' }).click()
  await expect(page.locator('.vue-flow__edge')).toHaveCount(1)

  // 4. 拖动画布中已有孤立节点到连线上，自动插入两节点之间
  // 先关闭自动串联，再添加一个独立「插齿伸缩」节点
  await page.locator('.topbar').getByText('自动串联').click()
  await page.locator('.palette').getByRole('button', { name: '插齿伸缩' }).click()
  await page.locator('.node-panel').getByRole('button', { name: /半伸/ }).click()
  await expect(page.locator('.task-node')).toHaveCount(3)
  await expect(page.locator('.vue-flow__edge')).toHaveCount(1)

  // 把第 3 个节点拖到第 1 条连线的中点（.flow-edge-label 附近）
  const edgeMid = await page.locator('.flow-edge-label').first().boundingBox()
  const node3Box = await page.locator('.task-node').nth(2).boundingBox()
  if (!edgeMid || !node3Box) throw new Error('节点或连线不可见')
  await page.mouse.move(node3Box.x + node3Box.width / 2, node3Box.y + node3Box.height / 2)
  await page.mouse.down()
  await page.mouse.move(edgeMid.x + edgeMid.width / 2, edgeMid.y + edgeMid.height / 2, { steps: 15 })
  await expect(page.locator('.drop-pill', { hasText: '松手插入此处' })).toBeVisible()
  await page.mouse.up()
  await expect(page.locator('.vue-flow__edge')).toHaveCount(2)

  // 5. 自动排版 + 首尾相接组成循环（节点 n2 尾连回起点 n1）
  await page.locator('.topbar').getByRole('button', { name: '自动排版' }).click()
  await page.waitForTimeout(400)
  // 找到最右侧尾节点（停留等待）连回起点（第一个插齿伸缩）
  const tailIdx = 1
  await connectNodes(page, tailIdx, 0)
  await expect(page.locator('.vue-flow__edge')).toHaveCount(3)
  await expect(page.locator('.loop-cfg')).toBeVisible()

  // 6. 填流程名，直接点「执行」（A5 自动保存）并在循环中点「本轮后停」（B8）
  await page.getByPlaceholder('流程名（支持中文）').fill('E2E循环插齿流程')
  await page.getByRole('button', { name: '执行', exact: true }).click()
  await expect(page.locator('.topbar .el-tag', { hasText: 'running' })).toBeVisible({ timeout: 10_000 })
  const stopRoundBtn = page.locator('.topbar').getByRole('button', { name: '本轮后停' })
  await expect(stopRoundBtn).toBeVisible({ timeout: 10_000 })
  await stopRoundBtn.click()
  await expect(page.locator('.topbar').getByRole('button', { name: '已设本轮后停' })).toBeVisible()
  await expect(page.locator('.topbar .el-tag', { hasText: 'succeeded' })).toBeVisible({ timeout: 30_000 })
})

test('用例20b：车载屏自定义任务与后台任务流一致并支持插齿伸缩与编辑互通', async ({ page, request }) => {
  test.setTimeout(60_000)
  await releaseEstopViaKiosk(request)
  await ensureSetupCompleted(request)
  await page.goto(`/?kiosk=${encodeURIComponent(kioskToken())}`)
  await expect(page.getByTestId('hmi-home')).toBeVisible({ timeout: 20_000 })

  await page.getByRole('button', { name: '自定义任务' }).click()
  await expect(page.getByTestId('hmi-task-editor')).toBeVisible()
  await page.locator('.palette').getByRole('button', { name: '前往点位' }).click()
  await page.locator('.node-panel .el-form-item', { hasText: 'goal_name' }).locator('input').first().fill('p1')
  await page.locator('.palette').getByRole('button', { name: '插齿伸缩' }).click()
  await page.locator('.node-panel').getByRole('button', { name: /半伸/ }).click()
  await expect(page.locator('.task-node')).toHaveCount(2)
  await expect(page.locator('.vue-flow__edge')).toHaveCount(1)

  const taskName = `屏上插齿${Date.now() % 100000}`
  await page.getByPlaceholder('流程名（支持中文）').fill(taskName)
  await page.locator('.topbar').getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.locator('.el-message--success', { hasText: '已保存' })).toBeVisible()

  // 返回首页 -> 任务清单 -> 校验可见且可点编辑重新载入画布 -> 清理测试任务
  await page.locator('.back-btn').click()
  await expect(page.getByTestId('hmi-home')).toBeVisible()
  await page.getByRole('button', { name: '任务清单' }).click()
  await expect(page.getByRole('heading', { name: taskName })).toBeVisible({ timeout: 10_000 })
  await page.locator('.card', { hasText: taskName }).getByRole('button', { name: '编辑' }).click()
  await expect(page.getByTestId('hmi-task-editor')).toBeVisible()
  await expect(page.locator('.task-node')).toHaveCount(2)
  await page.locator('.back-btn').click()

  await page.locator('.card', { hasText: taskName }).getByRole('button', { name: '删除' }).click()
  await page.locator('.el-message-box').getByRole('button', { name: '确定' }).click()
})
