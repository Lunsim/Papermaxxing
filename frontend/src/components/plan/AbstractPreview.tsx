import type { Preferences } from '../../api/client'
import type { ReadingSettings } from '../../lib/reading'
import { effectivePresentation, useAbstractPreview } from '../../lib/reading'

/** "How this paper will read": the abstract in the chosen presentation (PLAN.md §5.4). */
export function AbstractPreview({ paperId, settings, prefs }: { paperId: number; settings: ReadingSettings; prefs: Preferences | undefined }) {
  const eff = effectivePresentation(settings, prefs)
  const { data, isPending, isFetching } = useAbstractPreview(paperId, {
    presentation: eff.presentation,
    familiarity: settings.familiarity,
    explain_with: eff.explain_with,
    explain_with_custom: eff.explain_with_custom,
  })
  const label = eff.presentation === 'original' ? 'Original content' : eff.presentation === 'expanded' ? 'AI-expanded' : 'AI-summarized'
  const nothingAdded = eff.presentation === 'expanded' && data?.source === 'ai' && data.segments.every((s) => s.kind === 'original')

  return (
    <div>
      <p className="mb-2 hint">
        The abstract as it will read with your settings ({label}, {settings.familiarity} familiarity). Change the settings on the left to compare.
      </p>
      <div className={`border border-line bg-bg p-3 text-sm leading-relaxed ${isFetching ? 'opacity-60' : ''}`}>
        {isPending ? (
          <p className="hint">Writing a preview…</p>
        ) : (
          data?.segments.map((s, i) =>
            s.kind === 'added' ? (
              <span key={i} className="my-1 block border-l-2 border-line-soft pl-2 italic text-muted">
                {s.text}
              </span>
            ) : (
              <span key={i}>{s.text} </span>
            ),
          )
        )}
      </div>
      {data?.source === 'unavailable' && <p className="mt-1 hint">Preview unavailable: {data.note}</p>}
      {nothingAdded && <p className="mt-1 hint">Nothing added: at this familiarity the abstract needs no extra explanation.</p>}
      {eff.presentation === 'original' && <p className="mt-1 hint">You can still click “✦ Expand” on any paragraph while reading.</p>}
    </div>
  )
}
