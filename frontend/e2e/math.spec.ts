import { expect, test } from '@playwright/test'
import type { SourceDoc } from '../src/api/client'

test('math renders in selected text and AI answers alongside Markdown and citations', async ({ page }) => {
  const signup = await page.request.post('/api/auth/signup', {
    data: { username: 'math_rendering_' + Date.now().toString(36), password: 'test-only-password' },
  })
  expect(signup.ok()).toBeTruthy()
  expect((await page.request.post('/api/me/onboarded')).ok()).toBeTruthy()

  const add = await page.request.post('/api/papers/link', { data: { link: 'https://arxiv.org/abs/1706.03762' } })
  expect(add.ok()).toBeTruthy()
  const paper = await add.json()
  await expect.poll(async () => (await (await page.request.get('/api/papers/' + paper.id)).json()).status, { timeout: 180_000 }).toBe('ready')
  const created = await page.request.post('/api/readings', { data: { paper_id: paper.id } })
  expect(created.ok()).toBeTruthy()
  const reading = await created.json()

  const tex = 'x_i^2'
  const quote = 'The value is \\(' + tex + '\\) in this step.'
  let sourceId = ''
  await page.route('**/api/papers/' + paper.id + '/source', async (route) => {
    const response = await route.fetch()
    const source: SourceDoc = await response.json()
    const abstract = source.sections.find((section) => section.title === 'Abstract')
    expect(abstract).toBeDefined()
    const paragraph = source.paragraphs.find((p) => p.section_id === abstract?.id && p.sentence_ids.length > 0)
    sourceId = paragraph!.sentence_ids[0]
    const sentence = source.sentences.find((s) => s.id === sourceId)
    sentence!.text = quote
    await route.fulfill({ response, json: source })
  })

  await page.goto('/read/' + reading.id)
  const panel = page.getByRole('complementary', { name: 'AI help' })
  const sentence = page.locator('article [data-sid]').filter({ hasText: 'The value is' })
  const toolbar = page.getByRole('toolbar', { name: 'Selection actions' })
  await expect(sentence.locator('.katex')).toHaveCount(1)
  await sentence.getByText('The value is', { exact: false }).first().click()
  await toolbar.getByRole('button', { name: 'Ask' }).click()
  await expect(panel.locator('blockquote [data-math-tex]')).toHaveAttribute('data-math-tex', tex)

  // The selection starts inside the rendered formula and ends in the prose.
  await sentence.evaluate((el) => {
    const range = document.createRange()
    range.setStart(el.querySelector('.katex-html .mord')!.firstChild!, 0)
    range.setEndAfter(el.lastChild!)
    const selection = window.getSelection()!
    selection.removeAllRanges()
    selection.addRange(range)
    el.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
  })
  await toolbar.getByRole('button', { name: 'Ask' }).click()
  await expect(panel.locator('blockquote [data-math-tex]')).toHaveAttribute('data-math-tex', tex)
  await expect(panel.locator('blockquote')).not.toContainText('The value is')

  const threadId = 900001
  const answer = [
    '**Result**: \\(q_i k_j\\) and $d_k$. [' + sourceId + ']',
    '',
    '\\[q^2 + k^2\\]',
    '',
    '$$\\frac{q\\cdot k}{\\sqrt{d_k}}$$',
    '',
    'Code: ' + '\u0060$x_i$\u0060' + '. Prices: $5 and $10.',
  ].join('\n')
  const citations = {
    paper: [sourceId],
    web: [
      { title: 'External source', url: 'https://example.org/source' },
      { title: String.raw`\(\sup_{x \in \mu_{t} - 2\beta} L(x)\)`, url: 'https://arxiv.org/html/2410.01234' },
      { title: 'The experimental results demonstrate that the theoretical analysis transfers to practical app...', url: 'https://example.org/research-note' },
      { title: 'Selecting Contexts and Actions Our sampling rule builds on the one established in Li et al', url: 'https://arxiv.org/pdf/2510.01234' },
    ],
    web_status: 'results',
  }
  const controls = { length: 'short', depth: 'standard', external: true }
  let anchor: { quote: string } | undefined
  await page.route('**/api/threads/' + threadId, (route) => route.fulfill({ json: {
    id: threadId, kind: 'ask', title: 'Math rendering', anchor, messages: [
      { id: 1, role: 'assistant', content: answer, status: 'done', citations, controls },
    ],
  } }))
  await page.route('**/api/readings/' + reading.id + '/ask', async (route) => {
    anchor = route.request().postDataJSON().anchor
    expect(anchor?.quote).toContain('\\(' + tex + '\\)')
    expect(anchor?.quote).not.toContain('The value is')
    const event = (name: string, data: unknown) => 'event: ' + name + '\ndata: ' + JSON.stringify(data) + '\n\n'
    await route.fulfill({ contentType: 'text/event-stream', body:
      event('meta', { thread_id: threadId, message_id: 1 }) +
      event('delta', { text: answer }) +
      event('done', { message_id: 1, content: answer, citations }),
    })
  })
  await panel.getByLabel('Your question').fill('Explain these equations.')
  await panel.getByRole('button', { name: 'Send', exact: true }).click()
  const reply = panel.locator('.pm-answer')
  await expect(reply.locator('.katex')).toHaveCount(4)
  await expect(reply.locator('.katex-display')).toHaveCount(2)
  await expect(reply.locator('strong')).toHaveText('Result')
  await expect(reply.locator('code')).toHaveText('$x_i$')
  await expect(reply.getByText('Prices: $5 and $10.', { exact: false })).toBeVisible()
  await expect(reply.locator('[data-ref-chip]')).toBeVisible()
  await expect(reply.getByText('Web search results', { exact: true })).toBeVisible()
  await expect(reply.getByRole('link', { name: 'External source ↗' })).toHaveAttribute('href', 'https://example.org/source')
  await expect(reply.getByRole('link', { name: 'arxiv.org · 2410.01234 ↗' })).toHaveAttribute('href', 'https://arxiv.org/html/2410.01234')
  await expect(reply.getByRole('link', { name: 'example.org · research-note ↗' })).toHaveAttribute('href', 'https://example.org/research-note')
  await expect(reply.getByRole('link', { name: 'arxiv.org · 2510.01234 ↗' })).toHaveAttribute('href', 'https://arxiv.org/pdf/2510.01234')
})
