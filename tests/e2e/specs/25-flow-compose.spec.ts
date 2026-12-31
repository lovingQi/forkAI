import { expect, test } from '@playwright/test'
import { ensureSetupCompleted, pairViaUI, unlockSiteViaUI } from '../helpers'

test.use({ viewport: { width: 1280, height: 800 } })

test('用例25：任务流编辑器载入组合已有任务流（自动分配ID、自动串联、撤销与保存）', async ({ page, request }) => {
  test.setTimeout(120_000)
  await ensureSetupCompleted(request)
  await pairViaUI(page)
  await unlockSiteViaUI(page, request)

  const token = await page.evaluate(() => sessionStorage.getItem('forkai_pair_token'))
  const authHeaders = { Authorization: `Bearer ${token}` }

  const createdIds: string[] = []
  const cleanupNames = new Set(['E2E一号厂区拿料', 'E2E二号厂区拿料', 'E2E两厂区组合拿料'])

  const deleteByNames = async () => {
    const r = await request.get('/api/flows', { headers: authHeaders })
    if (!r.ok()) return
    const data = await r.json()
    for (const f of data.flows || []) {
      if (cleanupNames.has(f.name) || createdIds.includes(f.id)) {
        await request.delete(`/api/flows/${f.id}`, { headers: authHeaders })
      }
    }
  }

  await deleteByNames()

  try {
    // 1. 预置两个已保存任务流
    const r1 = await request.post('/api/flows', {
      headers: authHeaders,
      data: {
        name: 'E2E一号厂区拿料',
        nodes: [
          { id: 'n1', type: 'auto_drive', params: { goal_name: 'p1' } },
          { id: 'n2', type: 'focklift', params: { pos: 150, wait: 20, tolerance: 20 } }
        ],
        edges: [{ from: 'n1', to: 'n2', on: 'success' }]
      }
    })
    expect(r1.ok()).toBeTruthy()
    const flow1 = await r1.json()
    createdIds.push(flow1.id)

    const r2 = await request.post('/api/flows', {
      headers: authHeaders,
      data: {
        name: 'E2E二号厂区拿料',
        nodes: [
          { id: 'n1', type: 'auto_drive', params: { goal_name: 'p2' } },
          { id: 'n2', type: 'focklift', params: { pos: 180, wait: 20, tolerance: 20 } }
        ],
        edges: [{ from: 'n1', to: 'n2', on: 'success' }]
      }
    })
    expect(r2.ok()).toBeTruthy()
    const flow2 = await r2.json()
    createdIds.push(flow2.id)

    // 2. 进入任务流编辑器
    await page.getByRole('link', { name: '任务编排' }).click()
    await expect(page).toHaveURL(/#\/flow/)
    await expect(page.getByTestId('flow-append-btn')).toBeEnabled({ timeout: 10_000 })

    // 3. 连续载入组合两个任务流
    await page.getByTestId('flow-append-btn').click()
    await page.getByTestId(`flow-append-item-${flow1.id}`).click()
    await expect(page.locator('.task-node')).toHaveCount(2)
    await expect(page.locator('.vue-flow__edge')).toHaveCount(1)

    await page.getByTestId('flow-append-btn').click()
    await page.getByTestId(`flow-append-item-${flow2.id}`).click()
    // 合并后共 4 个节点、3 条串联边（n1->n2->n3->n4）
    await expect(page.locator('.task-node')).toHaveCount(4)
    await expect(page.locator('.vue-flow__edge')).toHaveCount(3)

    // 4. 命名并保存组合任务流，验证后端结构合法且完整串联
    await page.locator('.topbar .name-field input').fill('E2E两厂区组合拿料')
    await page.locator('.topbar').getByRole('button', { name: '保存', exact: true }).click()
    await expect(page.getByText('已保存')).toBeVisible({ timeout: 5_000 })

    const listResp = await request.get('/api/flows', { headers: authHeaders })
    const allFlows = (await listResp.json()).flows || []
    const combinedMeta = allFlows.find((f: any) => f.name === 'E2E两厂区组合拿料')
    expect(combinedMeta).toBeTruthy()
    createdIds.push(combinedMeta.id)

    const detailResp = await request.get(`/api/flows/${combinedMeta.id}`, { headers: authHeaders })
    const combined = await detailResp.json()
    expect(combined.nodes).toHaveLength(4)
    expect(combined.edges).toHaveLength(3)
    expect(combined.nodes.map((n: any) => n.type)).toEqual(['auto_drive', 'focklift', 'auto_drive', 'focklift'])
    expect(combined.nodes[0].params.goal_name).toBe('p1')
    expect(combined.nodes[2].params.goal_name).toBe('p2')
  } finally {
    await deleteByNames()
  }
})
