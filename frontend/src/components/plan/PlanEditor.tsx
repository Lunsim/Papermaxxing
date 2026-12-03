/**
 * Editable reading plan (PLAN.md §5.4): click the icon to cycle read/skim/optional/skip,
 * move rows up/down, see total time vs budget. Goal-fit warning and "Good to know first".
 */
import { useState } from 'react'
import type { Plan, PlanItem } from '../../lib/reading'
import { ACTION_CYCLE, ACTION_ICON, ACTION_LABEL } from '../../lib/reading'

const SKIM = 0.35

/** Full-read estimate (from the server; older plans may lack it). */
function fullMinutes(item: PlanItem): number {
  if (item.full_minutes) return item.full_minutes
  if (item.action === 'read' || item.action === 'optional') return item.minutes
  if (item.action === 'skim') return Math.max(1, Math.round(item.minutes / SKIM))
  return 5
}

export function PlanEditor({
  plan,
  budget,
  onChange,
  onRegenerate,
  loading,
  edited,
}: {
  plan: Plan
  budget: number
  onChange: (p: Plan) => void
  onRegenerate?: () => void
  loading?: boolean
  edited?: boolean
}) {
  const total = plan.items.filter((i) => i.action === 'read' || i.action === 'skim').reduce((a, i) => a + i.minutes, 0)
  const over = budget < 60 && total > budget * 1.1

  const update = (idx: number, item: PlanItem) => {
    const items = plan.items.map((x, i) => (i === idx ? item : x))
    onChange({ ...plan, items, source: 'user', total_minutes: items.filter((i) => i.action === 'read' || i.action === 'skim').reduce((a, i) => a + i.minutes, 0) })
  }
  const cycle = (idx: number) => {
    const item = plan.items[idx]
    const full = fullMinutes(item)
    const next = ACTION_CYCLE[(ACTION_CYCLE.indexOf(item.action as (typeof ACTION_CYCLE)[number]) + 1) % ACTION_CYCLE.length]
    const minutes = next === 'skim' ? Math.max(1, Math.round(full * SKIM)) : next === 'skip' ? 0 : full
    update(idx, { ...item, action: next, minutes, why: 'Changed by you' })
  }
  const readFullPaper = () => {
    const items = plan.items.map((item) => ({ ...item, action: 'read' as const, minutes: fullMinutes(item), why: 'Read the full paper' }))
    onChange({ ...plan, items, source: 'user', total_minutes: items.reduce((sum, item) => sum + item.minutes, 0) })
  }
  const move = (idx: number, dir: -1 | 1) => {
    const j = idx + dir
    if (j < 0 || j >= plan.items.length) return
    const items = [...plan.items]
    ;[items[idx], items[j]] = [items[j], items[idx]]
    onChange({ ...plan, items, source: 'user' })
  }

  return (
    <div className={loading ? 'opacity-60 transition-opacity' : ''}>
      <div className="mb-3 flex items-center gap-3">
        <button type="button" className="text-sm link" onClick={readFullPaper}>
          Read full paper
        </button>
        {onRegenerate && (
          <button type="button" className="text-sm link" onClick={onRegenerate}>
            {edited ? 'Reset to suggested plan' : 'Regenerate'}
          </button>
        )}
      </div>

      {plan.goal_fit.message && (
        <div role="alert" className="mb-3 border border-line bg-bg p-3">
          <p>⚠ {plan.goal_fit.message}</p>
          {plan.goal_fit.not_addressed.length > 0 && <p className="mt-1 hint">Not covered: {plan.goal_fit.not_addressed.join('; ')}</p>}
        </div>
      )}

      <ul className="border border-line bg-bg" aria-label="Reading plan">
        {plan.items.map((item, idx) => (
          <li key={item.section_id} className="group flex items-start gap-2 border-b border-line px-3 py-2.5 last:border-b-0">
            <button
              type="button"
              onClick={() => cycle(idx)}
              title={`${ACTION_LABEL[item.action]} — click to change`}
              aria-label={`${item.title}: ${ACTION_LABEL[item.action]}. Click to change.`}
              className="w-6 shrink-0 text-center text-base hover:opacity-60"
            >
              {ACTION_ICON[item.action]}
            </button>
            <div className="min-w-0 flex-1">
              <p className={`truncate ${item.action === 'skip' ? 'text-muted line-through decoration-line-soft' : ''}`}>{item.title}</p>
              {item.why && <PlanWhy why={item.why} />}
            </div>
            <span className="shrink-0 hint">{item.action === 'skip' ? 'skip' : item.action === 'optional' ? 'if time' : `${item.minutes} min`}</span>
            <span className="flex shrink-0 flex-col opacity-0 group-hover:opacity-100 focus-within:opacity-100">
              <button type="button" aria-label={`Move ${item.title} up`} className="px-1 text-[11px] leading-none hover:opacity-60" onClick={() => move(idx, -1)}>
                ▲
              </button>
              <button type="button" aria-label={`Move ${item.title} down`} className="px-1 text-[11px] leading-none hover:opacity-60" onClick={() => move(idx, 1)}>
                ▼
              </button>
            </span>
          </li>
        ))}
      </ul>

      <div className="mt-2 flex items-center gap-2">
        <p className="flex-1 hint">★ read · ◐ skim · ○ optional · – skip — click an icon to change it</p>
        <p className={`text-xs ${over ? 'font-bold text-danger' : 'text-muted'}`}>
          {total} min{budget < 60 ? ` / ${budget}` : ''}
        </p>
      </div>
      {plan.note && (
        <div className="mt-1 flex items-center gap-2">
          {plan.note && <p className="flex-1 hint">{plan.note}</p>}
        </div>
      )}

      {plan.prereqs.length > 0 && (
        <>
          <h3 className="section-title mt-4">Good to know first</h3>
          <div className="flex flex-wrap gap-1.5">
            {plan.prereqs.map((p) => (
              <span key={p.concept} className="chip bg-bg" title={p.why}>
                {p.concept}
              </span>
            ))}
          </div>
        </>
      )}
      {plan.goal_items.length > 0 && (
        <>
          <h3 className="section-title mt-4">By the end you should be able to</h3>
          <ul className="list-disc space-y-0.5 pl-5 text-sm">
            {plan.goal_items.map((g) => (
              <li key={g}>{g}</li>
            ))}
          </ul>
        </>
      )}
    </div>
  )
}

function PlanWhy({ why }: { why: string }) {
  const [open, setOpen] = useState(false)
  return (
    <button
      type="button"
      className={`block min-w-0 w-full text-left hint hover:text-fg ${open ? '' : 'truncate'}`}
      onClick={() => setOpen((value) => !value)}
      aria-expanded={open}
      title={open ? 'Hide reason' : 'Show full reason'}
    >
      {why}
    </button>
  )
}
