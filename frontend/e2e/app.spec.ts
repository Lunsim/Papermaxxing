import { expect, test, type Page } from '@playwright/test'

/**
 * One user's journey through M0–M2, in order:
 * sign up → onboarding → preferences → add a paper → plan / Ask Me → read → paper settings → log out / in.
 */
test.describe.configure({ mode: 'serial' })

const user = `e2e_${Date.now().toString(36)}`
const password = 'pass1234'
let page: Page

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage()
})
test.afterAll(async () => {
  await page.close()
})

test('sign up lands on short onboarding and saves the default goal', async () => {
  await page.goto('/')
  await expect(page).toHaveURL(/\/login/)
  await page.getByRole('link', { name: 'Create an account' }).click()
  await page.getByLabel('Username').fill(user)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByLabel('Confirm password').fill('nope')
  await page.getByRole('button', { name: 'Create account' }).click()
  await expect(page.getByRole('alert')).toHaveText("Passwords don't match.")
  await page.getByLabel('Confirm password').fill(password)
  await page.getByRole('button', { name: 'Create account' }).click()

  await expect(page).toHaveURL(/\/welcome/)
  await expect(page.getByRole('heading', { name: 'Welcome' })).toBeVisible()
  await page.getByRole('radio', { name: 'Ideas for my work' }).click()
  await page.getByRole('button', { name: 'Go to library' }).click()

  await expect(page).toHaveURL('http://localhost:5174/')
  await expect(page.getByRole('heading', { name: 'Add your first paper' })).toBeVisible()
})

test('preferences: saved onboarding answers persist, edits save, preview reacts', async () => {
  await page.getByRole('link', { name: 'My preferences' }).click()
  await expect(page.getByRole('heading', { name: 'My preferences' })).toBeVisible()
  await page.getByRole('button', { name: /Your goals/ }).click()
  await expect(page.getByRole('radio', { name: /Find ideas for my own work/ })).toBeChecked()
  await expect(page.getByRole('button', { name: /After reading/ })).toHaveCount(0)
  const preview = page.locator('aside').filter({ hasText: 'Preview' })
  await expect(preview.getByText('Original content', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: /Advanced settings/ }).click()
  await page.getByRole('button', { name: /How the paper is presented/ }).click()
  await page.getByRole('radio', { name: /^AI-summarized/ }).check()
  await expect(preview.getByText('AI-summarized')).toBeVisible()

  await page.getByRole('button', { name: /How AI helps/ }).click()
  await page.getByRole('radiogroup', { name: 'Answer length' }).getByRole('radio', { name: 'Long' }).click()
  await expect(page.getByText('You have unsaved changes.')).toBeVisible()
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('status')).toContainText('Saved')

  await page.reload()
  await page.getByRole('button', { name: /How AI helps/ }).click()
  await expect(page.getByRole('radiogroup', { name: 'Answer length' }).getByRole('radio', { name: 'Long' })).toHaveAttribute('aria-checked', 'true')
  await page.getByRole('button', { name: /Advanced settings/ }).click()
  await page.getByRole('button', { name: /How the paper is presented/ }).click()
  await expect(page.getByRole('radio', { name: /^AI-summarized/ })).toBeChecked()

  // Memory editor
  await page.getByRole('button', { name: /What Papermaxxing remembers/ }).click()
  await expect(page.getByLabel('Memory notes')).toHaveValue(/## Knows/)
})

test('add a paper by arXiv link: progress, TLDR + abstract, AI plan', async () => {
  await page.goto('/')
  await page.getByRole('button', { name: '+ Add paper' }).first().click()
  await expect(page.getByText('Only arXiv papers for now')).toBeVisible()
  const settings = page.getByRole('region', { name: '2. For this paper' })
  await expect(settings.getByRole('button', { name: 'Start reading →' })).toBeDisabled()
  await expect(page.getByText('Drop a PDF here')).toHaveCount(0)
  await page.getByLabel('arXiv or DOI link').fill('https://doi.org/10.1038/nature14539')
  await page.getByRole('button', { name: 'Add', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('only arXiv papers are supported')
  await page.getByLabel('arXiv or DOI link').fill('https://arxiv.org/abs/1706.03762')
  await page.getByRole('button', { name: 'Add', exact: true }).click()

  await expect(page.getByText('✓ Added')).toBeVisible({ timeout: 200_000 })
  await expect(page.getByText(/Attention is all you need/i).first()).toBeVisible()
  await expect(page.getByText(/^TLDR ·/)).toBeVisible({ timeout: 60_000 })
  await expect(page.getByText('Abstract', { exact: true }).first()).toBeVisible()

  const plan = page.getByRole('list', { name: 'Reading plan' })
  await expect(plan).toBeVisible({ timeout: 60_000 })
  await expect(plan.getByRole('listitem').first()).toContainText('Abstract')
  await expect(page.getByText(/min \/ 30/)).toBeVisible()
})

test('changing time re-plans; plan items are editable', async () => {
  await expect(page.getByRole('radiogroup', { name: 'Time' })).toHaveCount(0)
  await page.getByRole('button', { name: /Advanced options/ }).click()
  await page.getByRole('radiogroup', { name: 'Time' }).getByRole('radio', { name: '15 min' }).click()
  // Wait for the new plan to arrive and fit the shorter budget.
  const total = page.getByText(/^\d+ min \/ 15$/)
  await expect
    .poll(async () => Number(((await total.textContent()) ?? '999').split(' ')[0]), { timeout: 90_000 })
    .toBeLessThanOrEqual(17)

  const first = page.getByRole('list', { name: 'Reading plan' }).getByRole('listitem').nth(1)
  const icon = first.getByRole('button', { name: /Click to change/ })
  const before = await icon.textContent()
  await icon.click()
  await expect(icon).not.toHaveText(before ?? '')
  await expect(page.getByRole('button', { name: 'Reset to suggested plan' })).toBeVisible()
  await expect(first).toContainText('Changed by you')
})

test('custom goal + find-out question can trigger a goal-fit warning', async () => {
  await page.getByRole('radio', { name: 'Custom…' }).click()
  await page.getByPlaceholder(/Describe your goal/).fill('Learn how to train diffusion models for image generation')
  const warning = page.getByRole('alert').filter({ hasText: '⚠' })
  await expect(warning).toBeVisible({ timeout: 90_000 })
  await expect(warning).toContainText(/diffusion/i)
  // Back to a normal goal for the rest of the test.
  await page.getByRole('radio', { name: 'Main idea' }).click()
  await expect(page.getByRole('alert').filter({ hasText: '⚠' })).toHaveCount(0, { timeout: 90_000 })
})

test('✦ Ask Me suggests a familiarity level', async () => {
  await page.getByRole('button', { name: '✦ Ask Me' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('1.', { exact: false }).first()).toBeVisible({ timeout: 60_000 })
  const groups = dialog.locator('ol > li')
  await expect(groups).toHaveCount(3)
  for (let i = 0; i < 3; i++) await groups.nth(i).getByRole('radio').first().check()
  await dialog.getByRole('button', { name: 'Check my answers' }).click()
  await expect(dialog.getByText(/Suggested level/)).toBeVisible()
  await dialog.getByRole('button', { name: /^Use “/ }).click()
  await expect(dialog).toHaveCount(0)
})

test('Add Paper shows the abstract once and lets readers set citation highlights', async () => {
  await expect(page.getByText('Abstract', { exact: true }).first()).toBeVisible()
  await expect(page.getByRole('button', { name: 'Preview the paper', exact: true })).toHaveCount(0)
  const highlights = page.getByRole('radiogroup', { name: 'Reference highlight for this paper' })
  await expect(highlights.getByRole('radio', { name: 'Use my default (Whole paragraph)', exact: true })).toBeChecked()
  await highlights.getByRole('radio', { name: 'Exact sentence', exact: true }).click()
})

test('start reading under settings opens the reader with the saved plan', async () => {
  const settings = page.getByRole('region', { name: '2. For this paper' })
  await settings.getByRole('button', { name: 'Start reading →' }).click()
  await expect(page).toHaveURL(/\/read\/\d+/)
  const outline = page.getByRole('navigation', { name: 'Paper outline' })
  await expect(outline.getByText('★').first()).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Abstract' })).toBeVisible()
  await expect(page.locator('img[alt="Figure 1"]')).toHaveCount(1)
})

test('paper settings: changing the goal re-plans; plan edits save', async () => {
  await page.getByRole('button', { name: '⚙ Paper settings' }).click()
  const dialog = page.getByRole('dialog', { name: 'Settings for this paper' })
  await dialog.getByRole('radio', { name: 'How it works' }).click()
  await expect(dialog.getByText('Saving will update your reading plan')).toBeVisible()
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('reading plan updated', { timeout: 60_000 })

  await page.getByRole('button', { name: '⚙ Paper settings' }).click()
  await dialog.getByRole('button', { name: 'Reading plan' }).click()
  const row = dialog.getByRole('list', { name: 'Reading plan' }).getByRole('listitem').nth(2)
  await row.getByRole('button', { name: /Click to change/ }).click()
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('Reading plan saved')

  // An interaction-only change doesn't re-plan.
  await page.getByRole('button', { name: '⚙ Paper settings' }).click()
  await dialog.getByRole('button', { name: /Advanced options/ }).click()
  await expect(dialog.getByRole('radiogroup', { name: 'Reference highlight for this paper' }).getByRole('radio', { name: 'Exact sentence' })).toBeChecked()
  await dialog.getByText('Use my preferences').click()
  await dialog.getByRole('radiogroup', { name: 'Answer length for this paper' }).getByRole('radio', { name: 'Short' }).click()
  await expect(dialog.getByText('Saving will update your reading plan')).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByRole('status')).toHaveText('Settings saved')
})

test('custom explanation instructions can be saved and reset for this paper', async () => {
  const dialog = page.getByRole('dialog', { name: 'Settings for this paper' })
  async function openSettings() {
    await page.getByRole('button', { name: '⚙ Paper settings' }).click()
    await dialog.getByRole('button', { name: /Advanced options/ }).click()
  }

  await openSettings()
  const custom = dialog.getByLabel('Custom explanation instructions (optional)')
  await custom.fill('Explain equations step by step')
  await expect(dialog.getByText('Saving will update your reading plan')).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(dialog).toBeHidden()

  await openSettings()
  await expect(custom).toHaveValue('Explain equations step by step')
  await dialog.getByRole('button', { name: 'Use default instructions' }).click()
  await expect(custom).toHaveValue('')
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(dialog).toBeHidden()
})

// Presentation is changed only in Paper settings → Save (no top-bar switch).
async function setPresentation(label: 'Original content' | 'AI-expanded' | 'AI-summarized') {
  await page.getByRole('button', { name: '⚙ Paper settings' }).click()
  const dialog = page.getByRole('dialog', { name: 'Settings for this paper' })
  await dialog.getByRole('button', { name: /Advanced options/ }).click()
  const group = dialog.getByRole('radiogroup', { name: 'Presentation for this paper' })
  if (!(await group.isVisible())) await dialog.getByText('Use my preferences').click()
  const radio = group.getByRole('radio', { name: label })
  if (await radio.isChecked()) {
    await dialog.getByRole('button', { name: 'Cancel' }).click()
    return
  }
  await radio.check()
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByRole('status')).toContainText('re-rendering', { timeout: 60_000 })
}

// ---------------- M3: rendered reading blocks ----------------

test('switching to AI-summarized (Paper settings → Save) writes sections with source links', async () => {
  // (Preferences earlier made AI-summarized the default, so go via Original to see a real switch.)
  await setPresentation('Original content')
  await expect(page.getByText(/^Version \d+ · Original/)).toBeVisible()
  await setPresentation('AI-summarized')
  await expect(page.getByText(/^Version \d+ · AI-summarized/)).toBeVisible()
  await expect(page.getByRole('button', { name: '← Back to previous version' })).toBeVisible()
  await expect(page.getByRole('radiogroup', { name: 'Presentation' })).toHaveCount(0) // no switch in the top bar

  // Sections are written one at a time as you get near them, then show AI text with "↗ Original" links.
  const firstOriginal = page.getByRole('button', { name: '↗ Original' }).first()
  await expect(firstOriginal).toBeVisible({ timeout: 120_000 })
  await expect(page.getByRole('tooltip')).toHaveCount(0) // sources show on click, not on hover
  await firstOriginal.click()
  await expect(page.getByText(/^Original text ·/).first()).toBeVisible()
  await page.getByRole('button', { name: '↙ Hide original' }).first().click()
})

test('hard words are marked and show a definition', async () => {
  // New to the topic -> more terms get marked. This also re-renders (new version).
  await page.getByRole('button', { name: '⚙ Paper settings' }).click()
  const dialog = page.getByRole('dialog', { name: 'Settings for this paper' })
  await dialog.getByRole('button', { name: /Advanced options/ }).click()
  const newRadio = dialog.getByRole('radiogroup', { name: 'Familiarity' }).getByRole('radio', { name: 'New' })
  if ((await newRadio.getAttribute('aria-checked')) === 'true') {
    // Ask Me may already have set "New" (Save is then correctly disabled: nothing changed).
    await dialog.getByRole('button', { name: 'Cancel' }).click()
  } else {
    await newRadio.click()
    await dialog.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(page.getByRole('status')).toContainText('re-rendering', { timeout: 60_000 })
  }

  const term = page.locator('article [data-term]').first()
  await expect(term).toBeVisible({ timeout: 120_000 })
  await term.click()
  await expect(page.getByRole('dialog', { name: /^Definition:/ })).toBeVisible()
  await page.keyboard.press('Escape')
})

test('original mode: ✦ Expand adds an explanation you can remove', async () => {
  await setPresentation('Original content')
  await expect(page.getByText(/^Version \d+ · Original/)).toBeVisible({ timeout: 30_000 })
  const para = page.locator('article div[data-pid]').nth(1) // text paragraphs (footnotes have no Expand)
  const expand = para.getByRole('button', { name: 'Expand paragraph' })
  await expect(expand).toBeVisible()
  await expand.click()
  const aside = page.locator('article aside').filter({ has: page.getByRole('button', { name: 'Remove this explanation' }) })
  await expect(aside).toBeVisible({ timeout: 60_000 })
  await aside.getByRole('button', { name: 'Remove this explanation' }).click()
  await expect(aside).toHaveCount(0, { timeout: 15_000 })
})

test('back to the previous version', async () => {
  await page.getByRole('button', { name: '← Back to previous version' }).click()
  await expect(page.getByText(/^Version \d+ · AI-summarized/)).toBeVisible({ timeout: 15_000 })
})

// ---------------- M4: selection, highlights, notes, Explain / Ask, definitions ----------------

async function selectText(loc: import('@playwright/test').Locator) {
  await expect(async () => {
    await loc.scrollIntoViewIfNeeded()
    await loc.evaluate(async (el) => {
      // Scrolling dismisses the toolbar. Let that event settle before creating the selection.
      await new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))
      const r = document.createRange()
      r.selectNodeContents(el)
      const s = window.getSelection()!
      s.removeAllRanges()
      s.addRange(r)
      el.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
    })
    await expect(toolbar()).toBeVisible({ timeout: 1_000 })
  }).toPass({ timeout: 5_000 })
}

const toolbar = () => page.getByRole('toolbar', { name: 'Selection actions' })

test('select text → highlight and unhighlight', async () => {
  await setPresentation('Original content')
  await expect(page.getByText(/^Version \d+ · Original/)).toBeVisible({ timeout: 30_000 })
  const sentence = page.locator('article div[data-pid] [data-sid]').nth(2)
  await selectText(sentence)
  await toolbar().getByRole('button', { name: 'Highlight' }).click()
  await expect(page.getByRole('status')).toHaveText('Highlighted')
  await expect(sentence).toHaveClass(/pm-hl/)
  await selectText(sentence)
  await toolbar().getByRole('button', { name: 'Unhighlight' }).click()
  await expect(sentence).not.toHaveClass(/pm-hl/)
})

test('select text → note, shown in the Notes tab', async () => {
  const sentence = page.locator('article div[data-pid] [data-sid]').nth(3)
  const text = (await sentence.textContent())!.slice(0, 30)
  await selectText(sentence)
  await toolbar().getByRole('button', { name: 'Note' }).click()
  const dialog = page.getByRole('dialog', { name: /^New note/ })
  await dialog.getByLabel('Note text').fill('Why does this matter? bleu is 28')
  await dialog.getByRole('radio', { name: 'Question to revisit' }).click()
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByRole('tab', { name: 'Notes' })).toHaveAttribute('aria-selected', 'true')
  const panel = page.getByRole('complementary', { name: 'AI help' })
  await expect(panel.getByText('Why does this matter? bleu is 28')).toBeVisible()
  await expect(panel.getByText(text, { exact: false })).toBeVisible()
  await expect(panel.getByText(/· Question/)).toBeVisible()
})

test('Explain streams an answer with paper citations; quick actions and controls re-run', async () => {
  const sentence = page.locator('article div[data-pid] [data-sid]').nth(5)
  await selectText(sentence)
  await toolbar().getByRole('button', { name: 'Explain' }).click()
  const panel = page.getByRole('complementary', { name: 'AI help' })
  await expect(panel.getByText('You selected:')).toBeVisible()
  const chip = panel.getByRole('button', { name: /^§.*↗$|^Abstract.*↗$|¶\d+ ↗$/ }).first()
  await expect(chip).toBeVisible({ timeout: 60_000 })
  await expect(panel.getByLabel('Settings used for this answer').first()).toBeVisible()
  await chip.click() // jumps to the source and keeps it highlighted (light blue) until you click elsewhere
  await expect(page.locator('article [data-sid].pm-ref').first()).toBeVisible()
  await page.locator('article h2').first().click()
  await expect(page.locator('article .pm-ref')).toHaveCount(0)

  await page.getByRole('button', { name: '⚙ Paper settings' }).click()
  const dialog = page.getByRole('dialog', { name: 'Settings for this paper' })
  await dialog.getByRole('button', { name: /Advanced options/ }).click()
  const highlights = dialog.getByRole('radiogroup', { name: 'Reference highlight for this paper' })
  await highlights.getByRole('radio', { name: 'Whole paragraph', exact: true }).click()
  await expect(dialog.getByText('Saving will update your reading plan')).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByRole('status')).toHaveText('Settings saved')
  await chip.click()
  await expect(page.locator('article :is([data-pid], figcaption).pm-ref').first()).toBeVisible()

  await expect(panel.getByRole('radio', { name: 'Short' })).toBeChecked()
  await expect(panel.getByRole('radio', { name: 'Short' })).toHaveClass(/bg-inverse-bg/)
  await expect(panel.getByRole('radio', { name: 'Standard' })).toBeChecked()
  await expect(panel.getByRole('radio', { name: 'Paper only' })).toBeChecked()
  await expect(panel.getByText('Helpful to you?')).toHaveCount(0)
  await panel.getByRole('button', { name: 'Simpler' }).click()
  await expect(panel.getByLabel('Settings used for this answer').last()).toHaveText('Short · Intuitive · Paper only', { timeout: 60_000 })
  await panel.getByRole('radio', { name: 'Long' }).click()
  await panel.getByRole('radio', { name: 'Technical' }).click()
  await expect(panel.getByLabel('Settings used for this answer')).toHaveCount(2)
  await panel.getByRole('button', { name: 'Regenerate' }).click()
  await expect(panel.getByLabel('Settings used for this answer').last()).toHaveText('Long · Technical · Paper only', { timeout: 60_000 })
  await panel.getByRole('button', { name: 'Use my defaults' }).click()
  await expect(panel.getByRole('radio', { name: 'Short' })).toBeChecked()
  await panel.getByRole('button', { name: '+ Save to notes' }).first().click()
  await expect(page.getByRole('status')).toHaveText('Saved to notes')
})

test('follow-up continues in Ask; conversations are kept in history', async () => {
  const panel = page.getByRole('complementary', { name: 'AI help' })
  await panel.getByLabel('Follow-up question').fill('Can you say that in one sentence?')
  await panel.getByLabel('Follow-up question').press('Enter')
  await expect(page.getByRole('tab', { name: 'Ask' })).toHaveAttribute('aria-selected', 'true')
  await expect(panel.getByText('You: Can you say that in one sentence?')).toBeVisible()
  await expect(panel.getByLabel('Settings used for this answer').last()).toBeVisible({ timeout: 60_000 })

  // New conversation about the whole paper
  await panel.getByLabel('Conversation').selectOption('')
  await expect(panel.getByText('Asking about: the whole paper')).toBeVisible()
  await panel.getByLabel('Your question').fill('What is the single main contribution?')
  await panel.getByRole('button', { name: 'Send' }).click()
  await expect(panel.getByText('You: What is the single main contribution?')).toBeVisible()
  await expect(panel.getByLabel('Settings used for this answer').last()).toBeVisible({ timeout: 60_000 })
  const options = await panel.getByLabel('Conversation').locator('option').allTextContents()
  expect(options.some((o) => o.startsWith('Explain:'))).toBe(true)
  expect(options.some((o) => o.startsWith('What is the single main contribution?'))).toBe(true)
})

test('definition popup (Figma): short definition, 👎 rewrites it, Explain more opens the Explain panel', async () => {
  const term = page.locator('article [data-term]').first()
  await term.scrollIntoViewIfNeeded()
  await term.click()
  await expect(toolbar()).toHaveCount(0)
  const card = page.getByRole('dialog', { name: /^Definition:/ })
  await expect(card.getByText('Definition', { exact: true })).toBeVisible()
  await expect(card.getByRole('button', { name: 'Ask AI' })).toBeVisible()
  await expect(card.getByRole('button', { name: 'Save to notes' })).toBeVisible()
  await card.getByRole('button', { name: 'Not helpful' }).click()
  await card.getByRole('button', { name: 'Too technical' }).click()
  await expect(card.getByText(/didn't help/)).toBeVisible()
  await expect(card.getByText(/Rewriting it/)).toHaveCount(0, { timeout: 60_000 })
  await card.getByRole('button', { name: 'Save to notes' }).click()
  await expect(page.getByRole('status')).toHaveText('Saved to notes')

  await card.getByRole('button', { name: 'Explain more →' }).click()
  await expect(page.getByRole('tab', { name: 'Explain' })).toHaveAttribute('aria-selected', 'true')
  const panel = page.getByRole('complementary', { name: 'AI help' })
  await expect(panel.getByLabel('Settings used for this answer').first()).toBeVisible({ timeout: 60_000 })
})

test('notes: refine with AI and make review questions', async () => {
  await page.getByRole('tab', { name: 'Notes' }).click()
  const panel = page.getByRole('complementary', { name: 'AI help' })
  const card = panel.locator('div.border').filter({ hasText: 'Why does this matter? bleu is 28' }).first()
  await card.getByRole('button', { name: 'Note actions' }).click()
  await card.getByRole('menuitem', { name: '✦ Refine with AI' }).click()
  await expect(card.getByText('Suggested')).toBeVisible({ timeout: 60_000 })
  await card.getByRole('button', { name: 'Accept' }).click()
  await expect(page.getByRole('status')).toHaveText('Note updated')

  const savedFilter = panel.getByRole('radio', { name: 'Saved from AI' })
  await savedFilter.click()
  await expect(panel.getByText('Saved from AI', { exact: true }).last()).toBeVisible()
  await expect(panel.getByRole('link', { name: 'Export notes' })).toHaveCount(0)
  const note = panel.getByRole('button', { name: 'Note actions' }).last()
  await note.click()
  await panel.getByRole('menuitem', { name: '✦ Make review questions' }).click()
  await expect(page.getByRole('status')).toContainText(/review questions added|No questions/, { timeout: 90_000 })
})

test('whole figure: Explain figure sends the image and shows its thumbnail', async () => {
  const fig = page.locator('article figure').filter({ has: page.locator('img[alt="Figure 2"]') })
  await fig.scrollIntoViewIfNeeded()
  await fig.hover()
  await fig.getByRole('button', { name: 'Explain figure' }).click()
  const panel = page.getByRole('complementary', { name: 'AI help' })
  await expect(panel.getByRole('img', { name: 'Figure 2' })).toBeVisible()
  await expect(panel.getByLabel('Settings used for this answer').first()).toBeVisible({ timeout: 60_000 })
  await fig.hover()
  await fig.getByRole('button', { name: 'Note' }).click()
  await page.getByRole('dialog', { name: 'New note · Figure 2' }).getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('status')).toHaveText('Note saved')
})

test('AI off hides AI actions; highlights and notes still work', async () => {
  const panel = page.getByRole('complementary', { name: 'AI help' })
  await panel.getByRole('radiogroup', { name: 'AI help' }).getByRole('radio', { name: 'Off' }).click()
  await expect(page.getByRole('tab', { name: 'Explain' })).toHaveCount(0)
  const sentence = page.locator('article div[data-pid] [data-sid]').nth(6)
  await page.evaluate(() => window.getSelection()?.removeAllRanges())
  await sentence.click()
  await expect(toolbar().getByRole('button', { name: 'Note' })).toBeVisible()
  await expect(toolbar().getByRole('button', { name: 'Highlight' })).toBeVisible()
  await expect(toolbar().getByRole('button', { name: 'Explain' })).toHaveCount(0)
  await page.keyboard.press('Escape')
  await panel.getByRole('radiogroup', { name: 'AI help' }).getByRole('radio', { name: 'On' }).click()
  await expect(page.getByRole('tab', { name: 'Explain' })).toBeVisible()
})

// ---------------- M6: progress + memory ----------------

test('goal progress, reading status, and section checkmarks are visible', async () => {
  const outline = page.getByRole('navigation', { name: 'Paper outline' })
  await expect(outline.getByText('In progress', { exact: true })).toBeVisible()
  const bar = outline.getByRole('progressbar', { name: 'Reading goal progress' })
  await expect(bar).toBeVisible()
  await expect(bar).toHaveAttribute('aria-valuenow', /^\d+$/)
  const row = outline.getByRole('listitem').filter({ hasText: '1 Introduction' }).first()
  await row.hover()
  await row.getByRole('button', { name: /Mark as read: Introduction/ }).click()
  await expect(row.getByLabel('read', { exact: true })).toBeVisible()
  await row.hover()
  await row.getByRole('button', { name: /Mark as not read: Introduction/ }).click()
  await expect(row.getByLabel('read', { exact: true })).toHaveCount(0)
})

test('memory: paper settings show what the AI remembers about this reading', async () => {
  await page.getByRole('button', { name: '⚙ Paper settings' }).click()
  const dialog = page.getByRole('dialog', { name: 'Settings for this paper' })
  await dialog.getByRole('button', { name: /Advanced options/ }).click()
  await dialog.getByRole('button', { name: 'Reading memory' }).click()
  await expect(dialog.getByLabel('Reading memory')).toHaveValue(/## Understood/)
  await dialog.getByRole('button', { name: 'Cancel' }).click()
})

// ---------------- M7: Review ----------------

test('review: Mark complete → Review, a quiz round, sum up, notes, and source link', async () => {
  await expect(page.getByRole('banner').getByRole('button', { name: /Mark complete.*Review/ })).toHaveCount(0)
  await expect(page.getByText('Finished reading?')).toHaveCount(1) // end-of-paper card
  await page.getByRole('navigation', { name: 'Paper outline' }).getByRole('button', { name: 'Mark complete → Review' }).click()
  await expect(page).toHaveURL(/\/review\?reading=\d+/)
  await expect(page.getByRole('heading', { name: 'Review', exact: true })).toBeVisible()
  await expect(page.getByText('Complete', { exact: true })).toBeVisible()

  // Quiz: 3 questions, answer one
  await page.getByRole('button', { name: 'Start 3 questions' }).click()
  const options = page.getByRole('radiogroup', { name: 'Answer options' })
  await expect(options).toBeVisible({ timeout: 90_000 })
  await options.getByRole('radio').first().check()
  await page.getByRole('button', { name: 'Check' }).click()
  await expect(page.getByText(/^(✓ Correct\.|✗ Not quite)/)).toBeVisible()
  await expect(page.getByText(/You'll see this again in/)).toBeVisible()
  await page.getByRole('button', { name: 'Save question', exact: true }).click()
  await page.getByRole('button', { name: 'End quiz' }).click()
  await expect(page.getByRole('button', { name: /Revisit saved questions/ })).toBeEnabled()

  // Sum it up
  await page.getByRole('tab', { name: 'Sum it up' }).click()
  await page.getByLabel('Your summary').fill('The paper replaces recurrence with attention and gets better translation results while training faster.')
  await page.getByRole('button', { name: 'Compare with AI' }).click()
  await expect(page.getByText('Key points')).toBeVisible({ timeout: 90_000 })

  // Notes from the reader are listed.
  await expect(page.getByRole('heading', { name: 'My notes' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Go to text' }).first()).toBeVisible() // notes from the reader (text may have been refined by AI)
  await expect(page.getByRole('button', { name: 'Remind me in 3 days' })).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'Export notes' })).toHaveCount(0)

  // A source link opens the reader at that spot, highlighted
  const source = page.getByRole('link', { name: /^Read relevant section:/ }).first()
  await source.click()
  await expect(page).toHaveURL(/\/read\/\d+\?ref=/)
  await expect(page.locator('article .pm-ref').first()).toBeVisible({ timeout: 30_000 })
})

test('developer models page lists tasks', async () => {
  await page.goto('/dev/models')
  await expect(page.getByRole('heading', { name: 'Models (developer)' })).toBeVisible()
  await expect(page.getByRole('columnheader', { name: 'Last successful model' })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'render_summarized' })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'compute_plan' })).toBeVisible()
})

test('library shows the paper; log out and back in', async () => {
  await page.getByRole('link', { name: 'Papermaxxing' }).click()
  await expect(page.getByRole('link', { name: /^Attention is all you need$/i })).toBeVisible()
  await expect(page.getByText('Complete', { exact: true })).toBeVisible()
  await expect(page.getByRole('progressbar', { name: 'Reading goal progress' })).toBeVisible()
  await page.getByRole('button', { name: new RegExp(`${user} ▾`) }).click()
  await page.getByRole('menuitem', { name: 'Log out' }).click()
  await expect(page).toHaveURL(/\/login/)
  await page.getByLabel('Username').fill(user.toUpperCase())
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Log in' }).click()
  await expect(page.getByRole('link', { name: /^Attention is all you need$/i })).toBeVisible()
})
