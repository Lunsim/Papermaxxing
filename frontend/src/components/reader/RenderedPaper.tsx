/**
 * The paper as reading blocks (PLAN.md §5.5). Sections are generated lazily: when one comes
 * within ~1.5 screens it is requested, shows a "writing" placeholder, and fills in when ready.
 */
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { Paragraph, Reading } from '../../api/client'
import { keys, savePosition } from '../../lib/papers'
import { reportVisibility } from '../../lib/progress'
import { ensureSections, renderKey, useExpandParagraph, useRemoveBlock, type RenderOut, type RenderSection } from '../../lib/render'
import { toast } from '../../lib/toast'
import { FigureBlock, GeneratedBlock, ParagraphBlock, SectionHeading } from './blocks'
import { planTermMarks, type TermMarks } from './markTerms'
import { useReader } from './ReaderContext'
import { goToAnchor, useSourceIndex } from './SourceIndex'

type Props = {
  render: RenderOut
  readingId: number
  initialSentence: string | null
  initialRef?: string | null // 'S0412,S0413' or 'fig:fig-2': show this instead of the saved position
  onDone: () => void
  complete: boolean
  canExpand: boolean
  onCurrentSection: (id: string) => void
}

export function RenderedPaper({ render, readingId, initialSentence, initialRef, canExpand, onCurrentSection, onDone, complete }: Props) {
  const ref = useRef<HTMLDivElement>(null)
  const qc = useQueryClient()
  const idx = useSourceIndex()
  const { citationDetail } = useReader()
  const requested = useRef(new Set<string>())

  // ---- lazy generation: one section at a time — the earliest unwritten section near the viewport ----
  useEffect(() => {
    const root = ref.current
    // Do not spend AI requests generating an outdated version.
    if (!root || render.stale || (!canExpand && render.presentation !== 'original')) return
    const near = new Set<string>()
    let timer: number | undefined
    const request = () => {
      const busy = render.sections.some((s) => s.status === 'queued' || s.status === 'generating')
      if (busy) return // the server writes one section at a time; ask for the next when this one is done
      const next = render.sections.find((s) => near.has(s.section_id) && (s.status === 'pending' || s.status === 'failed') && !requested.current.has(s.section_id))
      if (!next) return
      requested.current.add(next.section_id)
      ensureSections(render.id, [next.section_id])
        .then((updated) => qc.setQueryData<RenderOut>(renderKey(readingId), (current) => current?.id === updated.id ? updated : current))
        .catch(() => {})
    }
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          const id = (e.target as HTMLElement).dataset.group!
          if (e.isIntersecting) near.add(id)
          else near.delete(id)
        }
        window.clearTimeout(timer)
        timer = window.setTimeout(request, 120)
      },
      { root, rootMargin: '800px 0px 800px 0px' },
    )
    root.querySelectorAll('[data-group]').forEach((el) => io.observe(el))
    return () => {
      io.disconnect()
      window.clearTimeout(timer)
    }
  }, [render.id, render.presentation, render.sections, render.stale, readingId, qc, canExpand])

  // A new render version starts with nothing requested.
  useEffect(() => {
    requested.current = new Set()
  }, [render.id])

  // ---- progress: time each section spends on screen (only while the tab is visible and the reader is active) ----
  useEffect(() => {
    const root = ref.current
    if (!root) return
    const visible = new Set<string>()
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          const id = (e.target as HTMLElement).dataset.group!
          if (e.isIntersecting) visible.add(id)
          else visible.delete(id)
        }
      },
      { root, rootMargin: '-25% 0px -25% 0px' }, // the middle half of the screen counts as "being read"
    )
    root.querySelectorAll('[data-group]').forEach((el) => io.observe(el))
    const acc: Record<string, number> = {}
    let last = Date.now()
    let lastActivity = Date.now()
    const active = () => (lastActivity = Date.now())
    const tick = window.setInterval(() => {
      const now = Date.now()
      const dt = now - last
      last = now
      if (document.visibilityState !== 'visible' || now - lastActivity > 120_000 || visible.size === 0) return
      visible.forEach((id) => (acc[id] = (acc[id] ?? 0) + dt / visible.size))
    }, 1000)
    const flush = () => {
      const body: Record<string, number> = {}
      for (const [k, v] of Object.entries(acc)) if (v >= 1000) body[k] = Math.round(v)
      for (const k of Object.keys(body)) delete acc[k]
      if (Object.keys(body).length) reportVisibility(readingId, body, qc).catch(() => {})
    }
    const flusher = window.setInterval(flush, 15_000)
    root.addEventListener('scroll', active, { passive: true })
    document.addEventListener('mousemove', active)
    document.addEventListener('keydown', active)
    return () => {
      flush()
      io.disconnect()
      window.clearInterval(tick)
      window.clearInterval(flusher)
      root.removeEventListener('scroll', active)
      document.removeEventListener('mousemove', active)
      document.removeEventListener('keydown', active)
    }
  }, [render.id, render.sections, readingId, qc])

  // ---- restore position once (original sentence, or the AI text that cites it, or its section) ----
  const restored = useRef<number | null>(null)
  useEffect(() => {
    if (initialRef && restored.current !== render.id) {
      const target = initialRef.startsWith('fig:') ? { figure_id: initialRef.slice(4), sentence_ids: [] } : { figure_id: null, sentence_ids: initialRef.split(',') }
      const t = window.setTimeout(() => {
        if (goToAnchor(target, citationDetail)) restored.current = render.id
      }, 300)
      return () => window.clearTimeout(t)
    }
    if (!initialSentence || restored.current === render.id) return
    const el =
      document.querySelector(`[data-sid="${initialSentence}"]`) ??
      document.querySelector(`[data-srcs~="${initialSentence}"]`) ??
      (() => {
        const p = idx.paragraphs.get(idx.sentences.get(initialSentence)?.paragraph_id ?? '')
        return p ? document.getElementById(p.section_id) : null
      })()
    if (el) {
      el.scrollIntoView({ block: 'center' })
      restored.current = render.id
    }
  }, [initialSentence, initialRef, render, idx, citationDetail])

  // ---- scroll-spy + saved position ----
  useEffect(() => {
    const root = ref.current
    if (!root) return
    let frame = 0
    let timer: number | undefined
    let lastSid: string | undefined
    const update = () => {
      frame = 0
      const top = root.getBoundingClientRect().top + 12
      const first = [...root.querySelectorAll<HTMLElement>('[data-block]')].find((el) => el.getBoundingClientRect().bottom > top)
      if (!first) return
      const sectionId = first.dataset.section ?? first.closest<HTMLElement>('[data-group]')?.dataset.group
      if (sectionId) onCurrentSection(sectionId)
      const sid = first.dataset.anchor
      if (!sectionId || !sid || sid === lastSid) return
      lastSid = sid
      window.clearTimeout(timer)
      timer = window.setTimeout(() => {
        savePosition(readingId, sectionId, sid).then((updated) => {
          const key = keys.reading(readingId)
          if (updated.status === 'in_progress' && qc.getQueryData<Reading>(key)?.status === 'not_started') {
            qc.setQueryData<Reading>(key, (current) => current && { ...current, status: 'in_progress' })
            qc.invalidateQueries({ queryKey: keys.readings })
          }
        }).catch(() => {})
      }, 1500)
    }
    const onScroll = () => {
      if (!frame) frame = requestAnimationFrame(update)
    }
    root.addEventListener('scroll', onScroll, { passive: true })
    const initial = window.setTimeout(update, 400)
    return () => {
      root.removeEventListener('scroll', onScroll)
      cancelAnimationFrame(frame)
      window.clearTimeout(timer)
      window.clearTimeout(initial)
    }
  }, [render.id, readingId, onCurrentSection, qc])

  return (
    <div ref={ref} className="min-w-0 flex-1 overflow-y-auto">
      <article className="mx-auto max-w-[700px] px-8 pb-24 pt-6">
        {render.sections.map((s) => (
          <SectionView key={`${render.id}-${s.section_id}`} section={s} render={render} readingId={readingId} canExpand={canExpand} />
        ))}
        <div className="mt-16 border border-line p-5 text-center">
          <p className="font-bold">Finished reading?</p>
          <p className="mb-3 text-sm text-muted">Check what stuck with a short quiz, sum it up in your own words, and see your notes.</p>
          <button className="btn-primary" onClick={onDone}>
            {complete ? 'Go to Review →' : 'Mark complete → Review'}
          </button>
        </div>
      </article>
    </div>
  )
}

function SectionView({ section: s, render, readingId, canExpand }: { section: RenderSection; render: RenderOut; readingId: number; canExpand: boolean }) {
  const idx = useSourceIndex()
  const qc = useQueryClient()
  const [showOriginal, setShowOriginal] = useState(false)
  const [front, setFront] = useState(false)
  const expand = useExpandParagraph(readingId)
  const remove = useRemoveBlock(readingId)
  const [expanding, setExpanding] = useState<string | null>(null)
  const marks = useMemo(() => planTermMarks(s.blocks, idx), [s.blocks, idx]) // hard words: first mention per section
  const head = idx.sections.get(s.section_id)
  const busy = s.status === 'queued' || s.status === 'generating' || s.status === 'pending'
  const ai = render.presentation !== 'original'

  const retry = () => ensureSections(render.id, [s.section_id]).then((r) => qc.setQueryData(renderKey(readingId), r))
  const writeAi = () => ensureSections(render.id, [s.section_id], true).then((r) => qc.setQueryData(renderKey(readingId), r))

  // Title page (authors, affiliations): collapsed by default.
  if (s.section_id === 'sec-front') {
    return (
      <div data-group={s.section_id} data-status={s.status}>
        <button className="mb-2 hint link" onClick={() => setFront((v) => !v)}>
          {front ? '▾' : '▸'} Title page (authors, affiliations)
        </button>
        {front && <Blocks section={s} marks={undefined} />}
      </div>
    )
  }

  const onExpand = (pid: string) => {
    setExpanding(pid)
    expand.mutate(
      { rvId: render.id, paragraphId: pid },
      { onSettled: () => setExpanding(null), onError: (e) => toast((e as Error).message) },
    )
  }

  const note = s.blocks.find((b) => b.type === 'skip_note')
  return (
    <section data-group={s.section_id} data-status={s.status} className="scroll-mt-6">
      {busy && (
        <>
          {head && <SectionHeading section={head} />}
          <div className="mb-6 animate-pulse space-y-2" aria-live="polite">
            <p className="hint">{render.stale ? 'Refresh this version to continue.' : ai && !canExpand ? 'Turn on AI help to generate this section, or choose Original in Paper settings.' : ai ? '✦ Writing this section for you…' : 'Loading original section…'}</p>
            <div className="h-3 w-full bg-surface" />
            <div className="h-3 w-11/12 bg-surface" />
            <div className="h-3 w-4/5 bg-surface" />
          </div>
        </>
      )}
      {s.status === 'failed' && (
        <>
          {head && <SectionHeading section={head} />}
          <p className="mb-6 text-danger">
            {s.error ?? 'Couldn’t write this section.'}{' '}
            {(!ai || canExpand) && <button className="link" onClick={retry}>Try again</button>}
          </p>
        </>
      )}
      {s.status === 'ready' && s.collapsed && (
        <>
          {head && <SectionHeading section={head} />}
          <div className="mb-6 border border-dashed border-line px-4 py-3" data-block data-section={s.section_id} data-anchor={note?.sentences[0]?.src[0]}>
            <p className="text-xs uppercase tracking-wide text-muted">– Skipped in your plan</p>
            {note && note.sentences.length > 0 && <GeneratedBlock block={note} />}
            <div className="flex flex-wrap gap-3 text-sm">
              <button className="link" onClick={() => setShowOriginal((v) => !v)} aria-expanded={showOriginal}>
                {showOriginal ? 'Hide section' : 'Show the original section'}
              </button>
              {ai && canExpand && (
                <button className="link" onClick={writeAi}>
                  Write the {render.presentation === 'expanded' ? 'AI-expanded' : 'AI-summarized'} version
                </button>
              )}
            </div>
          </div>
          {showOriginal && <Blocks section={s} marks={canExpand ? marks : undefined} skipHeading canExpand={canExpand} onExpand={onExpand} expanding={expanding} onRemove={(id) => remove.mutate({ rvId: render.id, blockId: id })} />}
        </>
      )}
      {s.status === 'ready' && !s.collapsed && (
        <>
          {s.error && <p className="mb-2 mt-6 border border-line-soft px-3 py-1.5 hint">{s.error}</p>}
          <Blocks section={s} marks={canExpand ? marks : undefined} canExpand={canExpand} onExpand={onExpand} expanding={expanding} onRemove={(id) => remove.mutate({ rvId: render.id, blockId: id })} />
        </>
      )}
    </section>
  )
}

function Blocks({
  section,
  marks,
  skipHeading,
  canExpand,
  onExpand,
  expanding,
  onRemove,
}: {
  section: RenderSection
  marks: TermMarks | undefined
  skipHeading?: boolean
  canExpand?: boolean
  onExpand?: (pid: string) => void
  expanding?: string | null
  onRemove?: (blockId: string) => void
}) {
  const idx = useSourceIndex()
  const joinedParagraphs = new Map<string, Paragraph>()
  const detachedMarkers = new Set<string>()
  const paragraphText = (p: Paragraph) => p.sentence_ids.map((id) => idx.sentences.get(id)?.text ?? '').join(' ').trim()
  // Some imports store a list marker separately from its paragraph. Repair only
  // adjacent original blocks in the same section; retain every sentence ID.
  for (let i = 0; i < section.blocks.length - 1; i++) {
    const markerBlock = section.blocks[i]
    const bodyBlock = section.blocks[i + 1]
    if (markerBlock.type !== 'original' || bodyBlock.type !== 'original') continue
    const marker = markerBlock.paragraph_id ? idx.paragraphs.get(markerBlock.paragraph_id) : undefined
    const body = bodyBlock.paragraph_id ? idx.paragraphs.get(bodyBlock.paragraph_id) : undefined
    if (!marker || !body || marker.kind !== 'list_item' || marker.section_id !== body.section_id) continue
    if (!/^[•●▪◦‣∙]$/u.test(paragraphText(marker))) continue
    if (body.kind !== 'text' || !paragraphText(body)) continue
    // An attached aside must stay beside its own paragraph.
    if (section.blocks.some((block) => block.after_paragraph_id === marker.id)) continue
    joinedParagraphs.set(bodyBlock.id, {
      ...body,
      kind: 'list_item',
      sentence_ids: [...marker.sentence_ids, ...body.sentence_ids],
    })
    detachedMarkers.add(markerBlock.id)
    i++
  }
  return (
    <>
      {section.blocks.map((b, i) => {
        if (detachedMarkers.has(b.id)) return null
        if (b.type === 'skip_note') return null
        if (b.type === 'heading') {
          if (skipHeading && i === 0) return null
          const sec = b.section_id ? idx.sections.get(b.section_id) : undefined
          return sec ? <SectionHeading key={b.id} section={sec} /> : null
        }
        if (b.type === 'original') {
          const p = joinedParagraphs.get(b.id) ?? (b.paragraph_id ? idx.paragraphs.get(b.paragraph_id) : undefined)
          if (!p) return null
          const hasAside = section.blocks.some((x) => x.type === 'expansion' && x.after_paragraph_id === p.id)
          return (
            <ParagraphBlock
              key={b.id}
              paragraph={p}
              marks={marks}
              onExpand={canExpand && onExpand && p.kind !== 'footnote' && !hasAside ? () => onExpand(p.id) : undefined}
              expanding={expanding === p.id}
            />
          )
        }
        if (b.type === 'figure') {
          const f = b.figure_id ? idx.figures.get(b.figure_id) : undefined
          return f ? <FigureBlock key={b.id} figure={f} paperId={idx.source.paper_id} /> : null
        }
        return <GeneratedBlock key={b.id} block={b} marks={marks} onRemove={b.origin === 'user' && onRemove ? () => onRemove(b.id) : undefined} />
      })}
    </>
  )
}
