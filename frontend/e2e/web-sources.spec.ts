import { expect, test } from '@playwright/test'

test('opt-in web search shows provider source links after reload', async ({ page }) => {
  const signup = await page.request.post('/api/auth/signup', {
    data: { username: `web_${Date.now().toString(36)}`, password: 'test-only-password' },
  })
  expect(signup.ok()).toBeTruthy()
  const onboarded = await page.request.post('/api/me/onboarded')
  expect(onboarded.ok()).toBeTruthy()

  const response = await page.request.post('/api/papers/link', { data: { link: 'https://arxiv.org/abs/1706.03762' } })
  expect(response.ok()).toBeTruthy()
  const paper = await response.json()
  await expect.poll(async () => (await (await page.request.get(`/api/papers/${paper.id}`)).json()).status, { timeout: 180_000 }).toBe('ready')

  const reading = await page.request.post('/api/readings', { data: { paper_id: paper.id } })
  expect(reading.ok()).toBeTruthy()
  const { id } = await reading.json()
  await page.goto(`/read/${id}`)

  const panel = page.getByRole('complementary', { name: 'AI help' })
  await panel.getByRole('tab', { name: 'Ask' }).click()
  await panel.getByRole('button', { name: /^Answer settings/ }).click()
  const sources = panel.getByRole('radiogroup', { name: 'Answer sources' })
  await expect(sources.getByRole('radio', { name: 'Paper only' })).toBeChecked()
  await sources.getByRole('radio', { name: '+ Web' }).click()
  await expect(sources.getByRole('radio', { name: '+ Web' })).toBeChecked()
  await panel.getByLabel('Your question').fill(
    'Use live web search for outside background. What is the latest stable scikit-learn release today? Cite the official release notes.',
  )
  await panel.getByRole('button', { name: 'Send' }).click()

  const link = panel.getByRole('link').filter({ hasText: /↗/ }).first()
  await expect(link).toHaveAttribute('href', /^https?:\/\//, { timeout: 90_000 })
  await expect(panel.getByLabel('Settings used for this answer')).toContainText('+ Web')
  const threadId = await panel.getByLabel('Conversation').inputValue()
  const threadResponse = await page.request.get(`/api/threads/${threadId}`)
  expect(threadResponse.ok()).toBeTruthy()
  const thread = await threadResponse.json()
  const links = thread.messages.at(-1).citations.web.map((source: { url: string }) => source.url)
  const displayedUrl = await link.getAttribute('href')
  expect(links).toContain(displayedUrl)

  await page.goto(`/read/${id}?thread=${threadId}`)
  await expect(panel.getByRole('link').filter({ hasText: /↗/ }).first()).toHaveAttribute('href', displayedUrl!)
})
