import { useMemo, useState } from 'react'
import { flattenTopics, useTopics } from '../../lib/prefs'

/** Searchable topic picker over the taxonomy (PLAN.md §5.2). Free text allowed. */
export function TopicPicker({ exclude, onPick, placeholder = 'Search or type a topic…' }: { exclude: string[]; onPick: (t: string) => void; placeholder?: string }) {
  const { data: tree } = useTopics()
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const all = useMemo(() => (tree ? flattenTopics(tree) : []), [tree])
  const taken = new Set(exclude.map((e) => e.toLowerCase()))
  const needle = q.trim().toLowerCase()
  const matches = all
    .filter((t) => !taken.has(t.name.toLowerCase()) && (!needle || t.name.toLowerCase().includes(needle) || t.path.toLowerCase().includes(needle)))
    .slice(0, 8)
  const exact = all.some((t) => t.name.toLowerCase() === needle)

  const pick = (t: string) => {
    onPick(t)
    setQ('')
  }

  return (
    <div className="relative max-w-md">
      <input
        className="input"
        value={q}
        placeholder={placeholder}
        onChange={(e) => {
          setQ(e.target.value)
          setOpen(true)
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && q.trim()) {
            e.preventDefault()
            pick(matches[0] && needle && matches[0].name.toLowerCase().startsWith(needle) ? matches[0].name : q.trim())
          }
        }}
        aria-label={placeholder}
      />
      {open && (matches.length > 0 || (needle && !exact)) && (
        <ul className="pop absolute z-20 mt-1 max-h-72 w-full overflow-y-auto">
          {matches.map((t) => (
            <li key={t.path + t.name}>
              <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => pick(t.name)} className="block w-full px-3 py-1.5 text-left hover:bg-surface">
                {t.name}
                {t.path && <span className="ml-2 hint">{t.path}</span>}
              </button>
            </li>
          ))}
          {needle && !exact && (
            <li>
              <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => pick(q.trim())} className="block w-full px-3 py-1.5 text-left hover:bg-surface">
                + Add “{q.trim()}”
              </button>
            </li>
          )}
        </ul>
      )}
    </div>
  )
}
