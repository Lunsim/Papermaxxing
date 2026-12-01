import { useCallback, useState } from 'react'

/**
 * Local editable copy of server data. `update(fn)` mutates a clone (immer-style),
 * `dirty` tells whether it differs from the original, `reset()` drops changes.
 */
export function useDraft<T>(source: T | undefined) {
  const [draft, setDraft] = useState<{ base: T | undefined; value: T | undefined }>({ base: source, value: source })
  // Re-sync when the server value changes (e.g. after a save), without an effect.
  let current = draft
  if (source !== draft.base) {
    current = { base: source, value: source }
    setDraft(current)
  }
  const update = useCallback((fn: (v: T) => void) => {
    setDraft((d) => {
      if (d.value === undefined) return d
      const next = structuredClone(d.value)
      fn(next)
      return { ...d, value: next }
    })
  }, [])
  const reset = useCallback(() => setDraft((d) => ({ ...d, value: d.base })), [])
  const dirty = current.value !== undefined && JSON.stringify(current.value) !== JSON.stringify(current.base)
  return { value: current.value, update, dirty, reset }
}
