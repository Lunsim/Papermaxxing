/**
 * Live preview of presentation + AI settings on a fixed sample passage (PLAN.md §5.2).
 * Single-style combinations come from a precomputed grid (instant); several styles or a
 * custom style ask the server (cached there).
 */
import { useQuery } from '@tanstack/react-query'
import { api, unwrap, type Preferences } from '../../api/client'
import grid from '../../data/preview-grid.json'
import type { PreviewOut } from '../../lib/prefs'
import { Segmented } from '../ui/controls'
import { useState } from 'react'
import { LEVEL_OPTIONS } from '../../lib/prefs'

type Seg = { kind: 'original' | 'added' | 'summary'; text: string }
type Grid = {
  sample: { title: string; passage: string; selection: string }
  render: Record<string, Record<string, Record<string, Seg[]>>>
  explain: Record<string, Record<string, Record<string, string>>>
}
const G = grid as Grid

export function PreviewPanel({ prefs }: { prefs: Preferences }) {
  const [level, setLevel] = useState<'new' | 'some' | 'expert'>('some')
  const mode = prefs.presentation.mode
  const styles: Preferences['ai']['explain_with'] = prefs.ai.explain_with.length ? prefs.ai.explain_with : ['plain']
  const custom = prefs.ai.explain_with_custom.trim()
  const fromGrid = styles.length === 1 && !custom
  const style = styles[0]

  const live = useQuery({
    queryKey: ['preview-sample', mode, level, styles, custom],
    enabled: !fromGrid && mode !== 'original',
    staleTime: Infinity,
    queryFn: () =>
      unwrap(
        api.POST('/api/preview/sample/render', {
          body: { presentation: mode, familiarity: level, explain_with: styles, explain_with_custom: custom },
        }),
      ) as Promise<PreviewOut>,
  })
  const liveExplain = useQuery({
    queryKey: ['preview-explain', prefs.ai.answer_length, level, styles, custom],
    enabled: !fromGrid,
    staleTime: Infinity,
    queryFn: () =>
      unwrap(
        api.POST('/api/preview/sample/explain', {
          body: { length: prefs.ai.answer_length, presentation: 'expanded', familiarity: level, explain_with: styles, explain_with_custom: custom },
        }),
      ),
  })

  const segments: Seg[] =
    mode === 'original'
      ? [{ kind: 'original', text: G.sample.passage }]
      : fromGrid
        ? G.render[mode]?.[level]?.[style] ?? []
        : ((live.data?.segments as Seg[] | undefined) ?? [])
  const explanation = fromGrid ? G.explain[prefs.ai.answer_length]?.[level]?.[style] : liveExplain.data?.text
  const nothingAdded = mode === 'expanded' && segments.length > 0 && segments.every((s) => s.kind === 'original')

  return (
    <div className="border border-line bg-surface p-4">
      <div className="mb-2 flex items-center gap-2">
        <b className="flex-1">Preview</b>
        <span className="hint">as if you were</span>
        <Segmented label="Preview familiarity" size="sm" options={[...LEVEL_OPTIONS]} value={level} onChange={setLevel} />
      </div>
      <p className="mb-3 hint">A sample passage, shown with your current choices. Change a setting to see the difference.</p>

      <div className="mb-4 border border-line bg-bg p-3 text-sm leading-relaxed">
        <p className="mb-1.5 label">
          {mode === 'original' ? 'Original content' : mode === 'expanded' ? 'AI-expanded' : 'AI-summarized'}
        </p>
        {!fromGrid && mode !== 'original' && live.isPending ? (
          <p className="hint">Generating preview…</p>
        ) : (
          <p>
            {segments.map((s, i) =>
              s.kind === 'added' ? (
                <span key={i} className="mx-0.5 block border-l-2 border-line-soft py-0.5 pl-2 italic text-muted">
                  {s.text}
                </span>
              ) : (
                <span key={i}>{s.text} </span>
              ),
            )}
          </p>
        )}
        {nothingAdded && <p className="mt-2 hint">Nothing added: at this level the passage needs no extra explanation.</p>}
        {mode === 'original' && <p className="mt-2 hint">In Original mode you can still click “✦ Expand” on any paragraph.</p>}
      </div>

      <p className="mb-1 label">Sample “Explain” answer</p>
      <p className="mb-1 text-sm italic">“{G.sample.selection}”</p>
      <div className="border border-line bg-bg p-3 text-sm leading-relaxed">
        {explanation ?? <span className="hint">{liveExplain.isError ? 'Preview unavailable.' : 'Generating…'}</span>}
      </div>
    </div>
  )
}
