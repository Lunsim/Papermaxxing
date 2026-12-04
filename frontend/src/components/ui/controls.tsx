/** Wireframe-style form controls matching the Figma (chips, segmented, radios, checkboxes). */
import { useId, useState, type ReactNode } from 'react'

export type Option<T extends string> = { value: T; label: string }

/** Single-select chips (role=radiogroup). */
export function ChipSelect<T extends string>({
  options,
  value,
  onChange,
  label,
}: {
  options: Option<T>[]
  value: T | null | undefined
  onChange: (v: T) => void
  label: string
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex flex-wrap gap-1.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={value === o.value ? 'chip-on' : 'chip'}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

/** Multi-select chips. */
export function ChipMulti<T extends string>({
  options,
  value,
  onChange,
  label,
  min = 0,
}: {
  options: Option<T>[]
  value: T[]
  onChange: (v: T[]) => void
  label: string
  min?: number
}) {
  const toggle = (v: T) => {
    if (value.includes(v)) {
      if (value.length > min) onChange(value.filter((x) => x !== v))
    } else onChange([...value, v])
  }
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-1.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={value.includes(o.value)}
          onClick={() => toggle(o.value)}
          className={value.includes(o.value) ? 'chip-on' : 'chip'}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

/** Joined segmented control (New | Some | Expert). */
export function Segmented<T extends string | number>({
  options,
  value,
  onChange,
  label,
  size = 'md',
}: {
  options: { value: T; label: string; disabled?: boolean }[]
  value: T | null // null = nothing selected (e.g. "use my default")
  onChange: (v: T) => void
  label: string
  size?: 'sm' | 'md'
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex border border-line">
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          disabled={o.disabled}
          onClick={() => onChange(o.value)}
          className={`border-r border-line last:border-r-0 disabled:cursor-not-allowed disabled:opacity-50 ${size === 'sm' ? 'px-2.5 py-0.5 text-xs' : 'px-3.5 py-1.5'} ${
            value === o.value ? 'bg-inverse-bg text-inverse-fg' : 'hover:bg-surface'
          }`}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

/** Vertical radio list ("When you read a paper, what do you mostly want?"). */
export function RadioList<T extends string>({
  options,
  value,
  onChange,
  label,
}: {
  options: (Option<T> & { hint?: string; help?: string })[]
  value: T
  onChange: (v: T) => void
  label: string
}) {
  const name = useId()
  return (
    <div role="radiogroup" aria-label={label} className="space-y-1.5">
      {options.map((o) => (
        <div key={o.value} className="flex items-start gap-1">
          <label className="flex min-w-0 cursor-pointer items-start gap-2">
            <input
              type="radio"
              name={name}
              checked={value === o.value}
              onChange={() => onChange(o.value)}
              className="mt-1 size-3.5 accent-[var(--fg)]"
            />
            <span>
              {o.label}
              {o.hint && <span className="block hint">{o.hint}</span>}
            </span>
          </label>
          {o.help && <HelpTip text={o.help} />}
        </div>
      ))}
    </div>
  )
}

export function HelpTip({ text }: { text: string }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  return (
    <span className="relative -mt-px shrink-0">
      <button
        type="button"
        className="inline-flex size-3.5 items-center justify-center text-[10px] leading-none text-muted opacity-60 hover:opacity-100 focus:opacity-100 focus:outline-none"
        aria-label="More information"
        aria-describedby={open ? id : undefined}
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
      >
        ?
      </button>
      {open && (
        <span id={id} role="tooltip" className="absolute left-0 top-full z-10 mt-1 w-64 border border-line bg-bg px-2 py-1.5 text-xs text-fg shadow-sm">
          {text}
        </span>
      )}
    </span>
  )
}

export function Checkbox({ checked, onChange, children, help }: { checked: boolean; onChange: (v: boolean) => void; children: ReactNode; help?: string }) {
  const checkbox = (
    <label className="flex cursor-pointer items-start gap-2">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-1 size-3.5 accent-[var(--fg)]" />
      <span>{children}</span>
    </label>
  )
  return help ? (
    <div className="flex items-start gap-1">
      {checkbox}
      <HelpTip text={help} />
    </div>
  ) : (
    checkbox
  )
}

/** A question with its title and a "what this changes" line (PLAN.md §5.2). */
export function Field({ title, effect, children }: { title: string; effect?: string; children: ReactNode }) {
  return (
    <div className="mb-5 last:mb-0">
      <div className="mb-1 font-bold">{title}</div>
      {effect && <p className="mb-2 hint">{effect}</p>}
      {children}
    </div>
  )
}

/** Collapsible preference card; shows a one-line summary when closed. */
export function Collapsible({
  title,
  summary,
  defaultOpen = false,
  children,
  onToggle,
}: {
  title: string
  summary?: string
  defaultOpen?: boolean
  children: ReactNode
  onToggle?: (open: boolean) => void
}) {
  const [open, setOpen] = useState(defaultOpen)
  const id = useId()
  return (
    <section className="mb-3 border border-line">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => {
          setOpen(!open)
          onToggle?.(!open)
        }}
        className="flex w-full items-center gap-3 px-5 py-4 text-left hover:bg-surface"
      >
        <span className="w-3 text-xs" aria-hidden>
          {open ? '▾' : '▸'}
        </span>
        <span className="font-bold">{title}</span>
        {!open && summary && <span className="ml-auto truncate pl-4 hint">{summary}</span>}
      </button>
      {open && (
        <div id={id} className="border-t border-line-soft px-5 pb-5 pt-4">
          {children}
        </div>
      )}
    </section>
  )
}
