import { expect, test } from '@playwright/test'

test('simplified empty state, configuration and dark theme', async ({ page }) => {
  await page.goto('/')
  await expect(page.locator('.welcome h1')).toBeVisible()
  await expect(page.getByLabel('输入 Vulkan 问题')).toBeVisible()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await expect(page.getByText('会话与偏好', { exact: true })).toBeVisible()
  await page.screenshot({ path: '/tmp/vulkan-rag-settings.png', fullPage: true })
  await page.getByRole('button', { name: '保存设置', exact: true }).click()
  await page.getByRole('button', { name: '展开会话列表' }).click()
  await page.getByRole('button', { name: '收起会话列表' }).click()
  await expect(page.getByRole('button', { name: '展开会话列表' })).toBeVisible()
  await page.screenshot({ path: '/tmp/vulkan-rag-home.png', fullPage: true })
  await page.evaluate(() => localStorage.setItem('vulkan-theme', 'dark'))
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await page.screenshot({ path: '/tmp/vulkan-rag-dark.png', fullPage: true })
})

test('streams an answer and opens local evidence without rendering injected HTML', async ({ page }) => {
  const id = '6c5db029-beb2-40e6-8adb-6b3294c11222'
  const evidence = [{ number: 1, id: 'e1', source: 'spec', title: 'Synchronization',
    text: 'An execution dependency is a dependency between operations.', rich_html: '<p>An execution dependency is a dependency between operations.</p><ul><li>First <code>operation</code> completes.</li></ul><script>window.evidenceInjected=true</script>', commit: 'a'.repeat(40),
    path: 'chapters/synchronization.adoc', anchor: 'sync', official_url: 'https://docs.vulkan.org/spec/latest/index.html#sync',
    conditions: { version: '1.4', extensions: [] }, continuation: false }]
  const conversation = { id, title: '同步问题', target_version: '1.4', extensions: [], updated_at: new Date().toISOString() }
  let asked = false
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/status') return route.fulfill({ json: {
      generation: { configured: true, model: 'test' }, embedding: { configured: true, model: 'test' },
      knowledge: { ready: true, chunk_count: 1, build_id: 'b', manifest: null },
    } })
    if (path === '/api/conversations') return route.fulfill({ json: route.request().method() === 'POST' ? conversation : [conversation] })
    if (path.endsWith('/messages') && route.request().method() === 'POST') {
      asked = true
      const frames = [['message', { id: 'assistant' }], ['evidence', { evidence, details: {} }],
        ['delta', { text: '【规范要求】执行依赖 [1]\n\n<script>window.injected=true</script>' }],
        ['done', { status: 'complete', details: {} }]]
      return route.fulfill({ contentType: 'text/event-stream', body: frames.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join('') })
    }
    if (path.endsWith('/messages')) return route.fulfill({ json: asked ? [
      { id: 'user', role: 'user', content: '同步问题', status: 'complete', evidence: [], details: {} },
      { id: 'assistant', role: 'assistant', parent_id: 'user', content: '【规范要求】执行依赖 [1]\n\n<script>window.injected=true</script>', status: 'complete', evidence, details: {} },
    ] : [] })
    return route.fulfill({ json: {} })
  })
  await page.goto('/')
  await page.getByLabel('输入 Vulkan 问题').fill('同步问题')
  await page.getByRole('button', { name: '发送问题' }).click()
  await expect(page.getByText('完成')).toBeVisible()
  await page.getByRole('button', { name: '查看引用 1', exact: true }).click()
  await expect(page.getByText(evidence[0].text, { exact: true })).toBeVisible()
  await expect(page.getByText('a'.repeat(40), { exact: true })).toBeVisible()
  expect(await page.evaluate(() => (window as any).injected)).toBeUndefined()
  await expect(page.locator('.evidence-text li code')).toHaveText('operation')
  expect(await page.evaluate(() => (window as any).evidenceInjected)).toBeUndefined()
  await page.screenshot({ path: '/tmp/vulkan-rag-evidence.png', fullPage: true })
})
