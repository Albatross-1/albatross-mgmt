import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

test('stack cards keep the issued ID below the name before and after configuration', async (t) => {
  const vite = await createServer({
    configFile: false,
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  })
  t.after(() => vite.close())
  const { StackSelector } = await vite.ssrLoadModule('/src/features/stacks/StackSelector.tsx')
  const stack = { display_name: '개발', region: 'ap-northeast-2', project: 'legacy', stack_id: 'stack-123456789abc' }
  for (const vpc_mode of ['pending', 'new', 'existing', 'terraform']) {
    const html = renderToStaticMarkup(createElement(StackSelector, {
      stacks: [{ ...stack, vpc_mode, configuration_id: vpc_mode === 'terraform' ? 'test11' : null, terraform_available: false }],
      active: stack.stack_id, onSelect() {},
    }))
    assert.match(html, /<strong>개발<\/strong><small[^>]*>stack-123456789abc<\/small>/)
    assert.doesNotMatch(html, /미구성/)
    if (vpc_mode === 'existing') assert.match(html, /관측 전용/)
    if (vpc_mode === 'terraform') assert.match(html, /Terraform · test11/)
  }
})
