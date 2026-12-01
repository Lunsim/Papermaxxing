/** Keyboard shortcuts (PLAN.md §5.1). Never fire while the reader is typing or using modifier keys. */

export function isTypingTarget(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null
  if (!t) return false
  const tag = t.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || t.isContentEditable
}

export function plainKey(e: KeyboardEvent): boolean {
  return !e.metaKey && !e.ctrlKey && !e.altKey && !isTypingTarget(e)
}

export const SHORTCUTS: { group: string; keys: [string, string][] }[] = [
  { group: 'Everywhere', keys: [['?', 'Show these shortcuts'], ['Esc', 'Close a popup, menu or dialog']] },
  {
    group: 'In the reader',
    keys: [
      ['J', 'Next section'],
      ['K', 'Previous section'],
      ['/', 'Ask a question about the paper'],
    ],
  },
  {
    group: 'With text selected',
    keys: [
      ['H', 'Highlight (or remove the highlight)'],
      ['N', 'Add a note'],
      ['E', 'Explain'],
      ['A', 'Ask about it'],
    ],
  },
]
