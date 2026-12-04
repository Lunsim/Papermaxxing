import { expect, test, type Page } from '@playwright/test'

/**
 * M8: keyboard shortcuts + empty/error states. Self-contained and (almost) AI-free:
 * the paper and reading are created through the API (no AI plan), and the reader stays in Original mode.
 */
test.describe.configure({ mode: 'serial' })

const user = `m8_${Date.now().toString(36)}`
let page: Page
let readingId: number

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage()
  await page.goto('/signup')
  await page.getByLabel('Username').fill(user)
  await page.getByLabel('Password', { exact: true }).fill('pass1234')
  await page.getByLabel('Confirm password').fill('pass1234')
  await page.getByRole('button', { name: 'Create account' }).click()
  await page.getByRole('button', { name: 'Skip setup' }).click()
  await expect(page.getByRole('heading', { name: 'Add your first paper' })).toBeVisible()

  // Add a paper and start reading via the API (shares the browser's login cookie).
  const api = page.request
  const paper = await (await api.post('/api/papers/link', { data: { link: 'https://arxiv.org/abs/1706.03762' } })).json()
  await expect.poll(async () => (await (await api.get(`/api/papers/${paper.id}`)).json()).status, { timeout: 200_000, intervals: [2000] }).toBe('ready')
  readingId = (await (await api.post('/api/readings', { data: { paper_id: paper.id } })).json()).id
})

test.afterAll(async () => {
  await page.close()
})

async function selectText(loc: import('@playwright/test').Locator) {
  await loc.scrollIntoViewIfNeeded()
  await loc.evaluate((el) => {
    const r = document.createRange()
    r.selectNodeContents(el)
    const s = window.getSelection()!
    s.removeAllRanges()
    s.addRange(r)
    el.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
  })
}

test('empty states: library list, Ask tab with no conversations', async () => {
  await page.goto('/')
  await expect(page.getByRole('link', { name: /^Attention is all you need$/i })).toBeVisible()
  await page.goto(`/read/${readingId}`)
  await page.getByRole('tab', { name: 'Ask' }).click()
  await expect(page.getByText(/No conversations yet/)).toBeVisible()
})

test('click a sentence to open actions without selecting text', async () => {
  const sentence = page.locator('article div[data-pid] [data-sid]').filter({ hasNot: page.locator('button') }).nth(1)
  await sentence.scrollIntoViewIfNeeded()
  await sentence.evaluate((el) => {
    window.getSelection()?.removeAllRanges()
  })
  const point = await sentence.evaluate((el) => {
    const rect = el.getClientRects()[0]
    return { x: rect.left + Math.min(rect.width / 2, 20), y: rect.top + rect.height / 2 }
  })
  await page.mouse.click(point.x, point.y)
  const actions = page.getByRole('toolbar', { name: 'Selection actions' })
  await expect(actions.getByRole('button', { name: 'Highlight' })).toBeVisible()
  await expect(actions.getByRole('button', { name: 'Note' })).toBeVisible()
  await expect(actions.getByRole('button', { name: 'Explain' })).toBeVisible()
  await expect(actions.getByRole('button', { name: 'Ask' })).toBeVisible()
  await page.mouse.move(2, 2)
  await expect(sentence).toHaveAttribute('data-sentence-selected', 'true')
  await expect(page.locator('[data-sentence-selected]')).toHaveCount(1)
  await page.keyboard.press('Escape')
  await expect(sentence).not.toHaveAttribute('data-sentence-selected', 'true')
  await expect(actions).toHaveCount(0)
  await page.mouse.click(point.x, point.y)
  await actions.getByRole('button', { name: 'Highlight' }).click()
  await expect(sentence).toHaveClass(/pm-hl/)
  await expect(sentence).not.toHaveAttribute('data-sentence-selected', 'true')
  await page.mouse.click(point.x, point.y)
  await actions.getByRole('button', { name: 'Unhighlight' }).click()
  await expect(sentence).not.toHaveClass(/pm-hl/)
  await expect(actions).toHaveCount(0)
})

test('keyboard: H highlights the selection, ? shows shortcuts, J jumps to the next section', async () => {
  const sentence = page.locator('article div[data-pid] [data-sid]').nth(2)
  await selectText(sentence)
  await expect(page.getByRole('toolbar', { name: 'Selection actions' })).toBeVisible()
  await page.keyboard.press('h')
  await expect(sentence).toHaveClass(/pm-hl/)

  await page.keyboard.press('?')
  await expect(page.getByRole('dialog', { name: 'Keyboard shortcuts' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: 'Keyboard shortcuts' })).toHaveCount(0)

  const scroller = page.locator('article').locator('..')
  const before = await scroller.evaluate((el) => el.scrollTop)
  await page.locator('article h2').first().click() // focus the page, not a text box
  await page.keyboard.press('j')
  await expect.poll(() => scroller.evaluate((el) => el.scrollTop)).not.toBe(before)

  // Shortcuts don't fire while typing
  await page.getByRole('tab', { name: 'Ask' }).click()
  await page.getByLabel('Your question').fill('?j')
  await expect(page.getByRole('dialog', { name: 'Keyboard shortcuts' })).toHaveCount(0)
})

test('errors: a failed action says so', async () => {
  await page.route('**/api/readings/*/highlights', (route) =>
    route.request().method() === 'POST' ? route.fulfill({ status: 500, body: '{"detail":"Database is busy"}', contentType: 'application/json' }) : route.continue(),
  )
  await selectText(page.locator('article div[data-pid] [data-sid]').nth(4))
  await page.getByRole('toolbar', { name: 'Selection actions' }).getByRole('button', { name: 'Highlight' }).click()
  await expect(page.getByRole('status')).toHaveText('Database is busy')
  await page.unroute('**/api/readings/*/highlights')
})

test('errors: unknown paper, and library offline with Try again', async () => {
  await page.goto('/read/999999')
  await expect(page.getByText('This paper isn’t in your library')).toBeVisible()

  await page.route('**/api/readings', (route) => route.abort())
  await page.goto('/')
  await expect(page.getByText("Couldn't load your library")).toBeVisible()
  await expect(page.getByText(/Can't reach the server/)).toBeVisible()
  await page.unroute('**/api/readings')
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByRole('link', { name: /^Attention is all you need$/i })).toBeVisible()
})

test('search finds papers and opens the reader', async () => {
  await page.goto('/')
  await page.getByLabel('Search papers, notes and conversations').fill('attention')
  await expect(page.getByRole('heading', { name: /^Papers/ })).toBeVisible()
  await page.getByRole('link', { name: /Attention is all you need/i }).first().click()
  await expect(page).toHaveURL(/\/read\/\d+/)
  await page.goto('/')
  await page.getByLabel('Search papers, notes and conversations').fill('zzzz-no-match')
  await expect(page.getByText('Nothing matches “zzzz-no-match”')).toBeVisible()
  await page.getByRole('button', { name: 'Clear search' }).first().click()
  await expect(page.getByRole('link', { name: /^Attention is all you need$/i })).toBeVisible()
})
