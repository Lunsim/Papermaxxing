import { useTheme, type ThemePref } from '../lib/theme'

const OPTIONS: { value: ThemePref; label: string; icon: string }[] = [
  { value: 'light', label: 'Light', icon: '☀' },
  { value: 'dark', label: 'Dark', icon: '☾' },
  { value: 'system', label: 'Match system', icon: '◐' },
]

/** Three-way segmented toggle: Light / Dark / System. */
export function ThemeToggle() {
  const [pref, setPref] = useTheme()
  return (
    <div role="radiogroup" aria-label="Theme" className="inline-flex border border-line">
      {OPTIONS.map((o) => {
        const on = pref === o.value
        return (
          <button
            key={o.value}
            role="radio"
            aria-checked={on}
            title={o.label}
            onClick={() => setPref(o.value)}
            className={`w-8 py-1 text-xs border-r border-line last:border-r-0 transition-colors ${
              on ? 'bg-inverse-bg text-inverse-fg' : 'hover:bg-surface'
            }`}
          >
            <span aria-hidden>{o.icon}</span>
            <span className="sr-only">{o.label}</span>
          </button>
        )
      })}
    </div>
  )
}
