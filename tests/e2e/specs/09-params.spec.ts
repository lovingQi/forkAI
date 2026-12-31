import { test, expect } from '@playwright/test'
import { ensureSetupCompleted, pairViaUI, unlockSiteViaUI } from '../helpers'

test('用例9：参数修改与备份', async ({ page, request }) => {
  await ensureSetupCompleted(request)
  await pairViaUI(page)
  await unlockSiteViaUI(page, request)
  await page.getByRole('link', { name: '参数配置', exact: true }).click()
  await expect(page).toHaveURL(/#\/params/)

  await expect(page.getByTestId('vehicle-param-view')).toBeVisible()
  await page.getByRole('button', { name: 'avoid' }).click()
  await page.getByRole('button', { name: '修改', exact: true }).click()
  const row = page.locator('.row', { hasText: '前方避障最大距离' })
  const input = row.locator('input').first()
  await expect(input).toBeEnabled()
  const before = await input.inputValue()
  const next = before === '2800' ? '2500' : '2800'
  await input.fill(next)
  await input.blur()
  await expect(page.getByTestId('vehicle-param-view')).toHaveAttribute('data-draft', '1')
  await page.getByRole('button', { name: '保存' }).click()
  const dialog = page.getByRole('dialog', { name: '确认参数改动' })
  await expect(dialog.getByText(before, { exact: true })).toBeVisible()
  await expect(dialog.getByText(next, { exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: '确认保存' }).click()
  await expect(page.getByText('已保存')).toBeVisible()
  await expect(page.getByTestId('vehicle-param-view')).toHaveAttribute('data-draft', '0')

  await page.getByRole('button', { name: '备份与恢复' }).click()
  await expect(page.getByRole('button', { name: '恢复' }).first()).toBeVisible()
})

test('用例9B：快捷卡片、文件级参数与高级目录树 JSON 编辑', async ({ page, request }) => {
  await ensureSetupCompleted(request)
  await pairViaUI(page)
  await unlockSiteViaUI(page, request)
  await page.getByRole('link', { name: '参数配置', exact: true }).click()
  await expect(page).toHaveURL(/#\/params/)

  // 6 大常用快捷卡片均应展示
  const grid = page.getByTestId('quick-cards-grid')
  await expect(grid).toBeVisible()
  for (const id of ['avoid', 'vehicle', 'laser', 'pallet', 'locator3d', 'speed']) {
    await expect(grid.locator(`[data-card-id="${id}"]`)).toBeVisible()
  }

  // 切到高级目录树 / JSON 视图并验证树加载
  await page.getByText('高级目录树 / JSON').click()
  await expect(page.getByText('ROS (jarvis/)')).toBeVisible()
  await expect(page.getByText('业务/设备')).toBeVisible()
  await expect(page.getByText('运行段(48)')).toBeVisible()

  // 若环境挂载了参数目录，验证打开白名单文件并执行 JSON 源码编辑保存 + 待重启提示
  const treeLocator = page.locator('.tree-pane').getByText('locator3d.json').first()
  const hasLocator = await treeLocator.isVisible().catch(() => false)
  if (hasLocator) {
    await treeLocator.click()
    const editor = page.getByTestId('json-file-editor')
    await expect(editor).toBeVisible()
    await page.getByRole('button', { name: '修改', exact: true }).click()
    await expect(editor).toBeEditable()
    const raw = await editor.inputValue()
    const parsed = JSON.parse(raw)
    const beforeThreads = parsed?.ndt?.thread_count ?? 4
    parsed.ndt = { ...(parsed.ndt || {}), thread_count: beforeThreads === 4 ? 3 : 4 }
    await editor.fill(JSON.stringify(parsed, null, 2))
    await page.getByRole('button', { name: '查看差异并保存' }).click()
    const dlg = page.getByRole('dialog', { name: '确认保存配置文件' })
    await expect(dlg).toBeVisible()
    await dlg.getByRole('button', { name: '确认写入文件' }).click()
    await expect(page.getByTestId('pending-restart-banner')).toBeVisible()
  }
})

test('用例9C：全局搜索框与高级目录树按参数名检索定位', async ({ page, request }) => {
  await ensureSetupCompleted(request)
  await pairViaUI(page)
  await unlockSiteViaUI(page, request)
  await page.getByRole('link', { name: '参数配置', exact: true }).click()
  await expect(page).toHaveURL(/#\/params/)

  // 1. 在首页快捷卡片页，顶部全局搜索跨卡片与运行段参数 key（默认选中 avoid，搜 robot 的 size_width）
  const globalInput = page.getByTestId('global-param-search').locator('input').first()
  await globalInput.fill('size_width')
  const dropdown = page.getByTestId('global-search-dropdown')
  await expect(dropdown).toBeVisible()
  await expect(dropdown.getByText('size_width').first()).toBeVisible()

  // 点击运行段命中，应自动切到高级目录树 -> 运行段并定位到该参数
  await dropdown.locator('.sd-group', { hasText: '运行段参数' }).locator('.sd-item').first().click()
  await expect(page.getByTestId('explorer-search-input')).toBeVisible()
  await expect(page.locator('[data-param-key="robot:size_width"]')).toBeVisible()

  // 2. 若挂载了参数目录，验证顶部全局搜索 + 高级目录树左侧都能直接搜磁盘 JSON 参数名并打开定位
  const paramsRes = await request.get('/api/console/params')
  const paramsJson = await paramsRes.json()
  if (paramsJson.paramsRootAvailable) {
    // 2a. 顶部全局搜索框直接搜磁盘配置文件参数 key 并点击跳转到文件定位
    await globalInput.fill('fine_resolution_m')
    await expect(dropdown).toBeVisible()
    const fileGroup = dropdown.locator('.sd-group', { hasText: '磁盘配置文件参数' })
    await expect(fileGroup.getByText('ndt.fine_resolution_m')).toBeVisible()
    await fileGroup.locator('.sd-item').first().click()
    await expect(page.getByTestId('file-locate-bar')).toContainText('ndt.fine_resolution_m')
    await expect(page.getByTestId('json-file-editor')).toBeVisible()

    // 2b. 高级目录树左侧搜索框直接搜另一磁盘配置文件参数并定位
    const explorerInput = page.getByTestId('explorer-search-input').locator('input').first()
    await explorerInput.fill('extra_dis')
    const hitsBox = page.getByTestId('explorer-param-hits')
    await expect(hitsBox).toBeVisible()
    await expect(hitsBox.getByText('get_pallet.extra_dis')).toBeVisible()
    await hitsBox.getByText('get_pallet.extra_dis').first().click()
    await expect(page.getByTestId('file-locate-bar')).toContainText('get_pallet.extra_dis')
    await expect(page.getByTestId('json-file-editor')).toBeVisible()
  }
})
