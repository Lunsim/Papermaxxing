import { GoalProgressBar } from '../components/GoalProgressBar'
import { ErrorState } from '../components/ui/States'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ApiError, type SourceDoc } from '../api/client'
import { PaperSettingsModal } from '../components/plan/PaperSettingsModal'
import { AiPanel, type PanelTab } from '../components/reader/AiPanel'
import { NotePopover } from '../components/reader/NotePopover'
import { ReaderCtx, type ReaderState } from '../components/reader/ReaderContext'
import { RenderedPaper } from '../components/reader/RenderedPaper'
import { SelectionToolbar } from '../components/reader/SelectionToolbar'
import { buildIndex, SourceCtx } from '../components/reader/SourceIndex'
import { ThemeToggle } from '../components/ThemeToggle'
import { useReading, useSource } from '../lib/papers'
import { usePrefs } from '../lib/prefs'
import { ACTION_ICON, ACTION_LABEL, readingStatusLabel, type PlanOut, usePlan } from '../lib/reading'
import { PRESENTATION_LABEL, type RenderOut, useActivateRender, useRender, useRerender } from '../lib/render'
import { plainKey } from '../lib/shortcuts'
import { DEFAULT_ANSWER_CONTROLS, useHighlights, type Anchor, type AnswerSettings, type Controls } from '../lib/interactions'
import { useStreamingThread } from '../lib/useStreamingThread'
import { useMarkDone, useProgress, useTickGoal, useTickSection } from '../lib/progress'

/**
 * Reader (PLAN.md §5.5), M1: Original mode only.
 * Left: reading status, sections and figures. Centre: the paper. Right: AI panel.
 */
export function ReaderPage() {
  const readingId = Number(useParams().readingId)
  return <PaperReader key={readingId} readingId={readingId} />
}

function PaperReader({ readingId }: { readingId: number }) {
  const [searchParams] = useSearchParams()
  const initialRef = searchParams.get('ref') // from Review / search: a source or a note's 'Go to text'
  const initialThread = searchParams.get('thread') ? Number(searchParams.get('thread')) : null // from search
  const { data: reading, isError, error: readingError, refetch: refetchReading } = useReading(readingId)
  const { data: source, isError: sourceError } = useSource(reading?.paper.id)
  const { data: plan } = usePlan(readingId)
  const { data: render, isError: renderError, error: renderErr, refetch: refetchRender } = useRender(readingId)
  const { data: prefs } = usePrefs()
  const [current, setCurrent] = useState<string | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const markDone = useMarkDone(readingId)
  const navigate = useNavigate()
  const complete = reading?.status === 'done'
  const finish = () => {
    const openReview = () => navigate(`/review?reading=${readingId}`)
    if (complete) openReview()
    else if (!markDone.isPending) markDone.mutate(undefined, { onSuccess: openReview })
  }
  // When the reader leaves, let the server update memory if a few things happened.
  useEffect(() => {
    const url = `/api/readings/${readingId}/session-end`
    const end = () => navigator.sendBeacon(url)
    window.addEventListener('pagehide', end)
    return () => {
      window.removeEventListener('pagehide', end)
      fetch(url, { method: 'POST', credentials: 'include', keepalive: true }).catch(() => {})
    }
  }, [readingId])
  const index = useMemo(() => (source ? buildIndex(source, render?.terms ?? []) : null), [source, render?.terms])

  // ---- M4: interactions ----
  const paperRef = useRef<HTMLDivElement>(null)
  const { data: highlights } = useHighlights(readingId)
  const highlighted = useMemo(() => new Set((highlights ?? []).flatMap((h) => h.anchor.sentence_ids)), [highlights])
  const [aiOverride, setAiOverride] = useState(() => localStorage.getItem(`pm-ai-${readingId}`))
  const aiOn = aiOverride ? aiOverride === 'on' : !!prefs && prefs.data.ai.mode !== 'never'
  const [tab, setTab] = useState<PanelTab>(initialThread ? 'ask' : 'explain')
  const [askAnchor, setAskAnchor] = useState<Anchor | null>(null)
  const [noteAnchor, setNoteAnchor] = useState<Anchor | null>(null)
  const [controls, setControls] = useState<Controls>(DEFAULT_ANSWER_CONTROLS)
  const explain = useStreamingThread(readingId)
  const ask = useStreamingThread(readingId)
  const setAiOn = (on: boolean) => {
    if (!on) {
      explain.stop()
      ask.stop()
    }
    const value = on ? 'on' : 'off'
    localStorage.setItem(`pm-ai-${readingId}`, value)
    setAiOverride(value)
  }
  const [openedThread, setOpenedThread] = useState<number | null>(null)
  if (initialThread && openedThread !== initialThread) {
    setOpenedThread(initialThread)
    ask.setThreadId(initialThread)
  }
  const readerState: ReaderState = {
    readingId,
    highlighted,
    aiOn,
    familiarity: reading?.settings.familiarity ?? 'some',
    citationDetail: reading?.settings.citation_detail ?? prefs?.data.ai.citation_detail ?? 'paragraph',
    openExplain: (anchor) => {
      setTab('explain')
      explain.start(`/api/readings/${readingId}/explain`, { anchor, controls }, { newThread: true })
    },
    openAsk: (anchor) => {
      ask.stop()
      ask.setThreadId(null)
      setAskAnchor(anchor)
      setTab('ask')
    },
    openNote: (anchor) => setNoteAnchor(anchor),
  }

  // Keyboard: J / K = next / previous section, / = ask about the paper (PLAN.md §5.1).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!plainKey(e)) return
      const scroller = paperRef.current?.querySelector<HTMLElement>('.overflow-y-auto')
      if ((e.key === 'j' || e.key === 'k') && scroller) {
        const top = scroller.getBoundingClientRect().top
        const groups = [...scroller.querySelectorAll<HTMLElement>('[data-group]')].filter((g) => g.dataset.group !== 'sec-front')
        const target =
          e.key === 'j'
            ? groups.find((g) => g.getBoundingClientRect().top > top + 30)
            : [...groups].reverse().find((g) => g.getBoundingClientRect().top < top - 30)
        if (target) {
          e.preventDefault()
          target.scrollIntoView({ behavior: 'smooth', block: 'start' })
        }
      } else if (e.key === '/' && aiOn) {
        e.preventDefault()
        ask.stop()
        ask.setThreadId(null)
        setAskAnchor(null)
        setTab('ask')
        setTimeout(() => document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Your question"]')?.focus(), 50)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [aiOn, ask])


  if (isError) {
    const missing = readingError instanceof ApiError && readingError.status === 404
    return (
      <div className="mx-auto max-w-lg px-6 py-20">
        <ErrorState title={missing ? 'This paper isn’t in your library' : 'Couldn’t open this paper'} error={missing ? null : readingError} onRetry={missing ? undefined : () => refetchReading()}>
          <Link to="/" className="link">
            Back to the library
          </Link>
        </ErrorState>
      </div>
    )
  }
  if (!reading) return <Centered>Loading…</Centered>
  if (sourceError) return <Centered>This paper is still being processed. <Link to={`/add?paper=${reading.paper.id}`} className="link">See progress</Link></Centered>

  const s = reading.settings
  const defaults: AnswerSettings = {
    length: (!s.use_my_preferences ? s.overrides.answer_length : null) ?? prefs?.data.ai.answer_length ?? 'short',
    depth: prefs?.data.ai.technical_depth ?? 'standard',
    external: false,
  }

  return (
    <div className="flex h-screen flex-col">
      <header className="flex h-14 shrink-0 items-center gap-5 border-b-2 border-line px-6">
        <Link to="/" className="text-lg font-bold">
          Papermaxxing
        </Link>
        <div className="flex min-w-0 flex-1 justify-center">
          <b className="truncate">{reading.paper.title}</b>
        </div>
        <ThemeToggle />
        <button className="btn btn-sm" onClick={() => setSettingsOpen(true)}>
          ⚙ Paper settings
        </button>
      </header>
      {render && <VersionBanner readingId={readingId} render={render} />}

      {renderError ? (
        <div className="mx-auto max-w-lg px-6 py-20">
          <ErrorState title="Couldn’t load the paper" error={renderErr} onRetry={() => refetchRender()} />
        </div>
      ) : !source || !index || !render ? (
        <Centered>Loading paper…</Centered>
      ) : (
        <SourceCtx.Provider value={index}>
          <ReaderCtx.Provider value={readerState}>
            <div className="flex min-h-0 flex-1">
              <LeftRail source={source} current={current} readingId={readingId} plan={plan ?? null} status={reading.status} onDone={finish} />
              <div ref={paperRef} className="flex min-w-0 flex-1">
                <RenderedPaper
                  render={render}
                  readingId={readingId}
                  initialSentence={reading.last_position?.sentence_id ?? null}
                  initialRef={initialRef}
                  onDone={finish}
                  complete={complete}
                  canExpand={aiOn}
                  onCurrentSection={setCurrent}
                />
              </div>
              <AiPanel
                tab={tab}
                setTab={setTab}
                explain={explain}
                ask={ask}
                askAnchor={askAnchor}
                setAskAnchor={setAskAnchor}
                aiOn={aiOn}
                setAiOn={setAiOn}
                controls={controls}
                defaults={defaults}
                setControls={setControls}
              />
            </div>
            <SelectionToolbar rootRef={paperRef} />
            {noteAnchor && <NotePopover anchor={noteAnchor} onClose={() => setNoteAnchor(null)} onSaved={() => (setNoteAnchor(null), setTab('notes'))} />}
          </ReaderCtx.Provider>
        </SourceCtx.Provider>
      )}
      {settingsOpen && <PaperSettingsModal reading={reading} plan={plan ?? null} onClose={() => setSettingsOpen(false)} />}
    </div>
  )
}

/** "Back to previous version" + "your settings changed since this version" (PLAN.md §6.7). */
function VersionBanner({ readingId, render }: { readingId: number; render: RenderOut }) {
  const activate = useActivateRender(readingId)
  const rerender = useRerender(readingId)
  if (!render.previous_id && !render.stale) return null
  return (
    <div className="flex shrink-0 items-center gap-3 border-b border-line-soft bg-surface px-6 py-1.5 text-xs">
      <span>
        Version {render.version} · {PRESENTATION_LABEL[render.presentation]} · {render.familiarity} familiarity
      </span>
      {render.stale && (
        <>
          <span className="hint">This version is out of date. Apply your current settings to refresh it.</span>
          <button className="link" disabled={rerender.isPending || activate.isPending} onClick={() => rerender.mutate(undefined)}>
            {rerender.isPending ? 'Refreshing…' : 'Re-render with current settings'}
          </button>
          {rerender.isError && <span className="text-danger" role="alert">Couldn’t refresh this version. Try again.</span>}
        </>
      )}
      {render.previous_id && (
        <button className="ml-auto link" disabled={activate.isPending || rerender.isPending} onClick={() => activate.mutate(render.previous_id!)}>
          ← Back to previous version
        </button>
      )}
    </div>
  )
}

function Centered({ children }: { children: React.ReactNode }) {
  return <div className="flex flex-1 items-center justify-center gap-2 p-10 text-muted">{children}</div>
}

function LeftRail({
  source,
  current,
  readingId,
  plan,
  status,
  onDone,
}: {
  source: SourceDoc
  current: string | null
  readingId: number
  plan: PlanOut | null
  status: string
  onDone: () => void
}) {
  const sections = source.sections.filter((s) => s.id !== 'sec-front')
  const figures = source.figures.filter((f) => f.label)
  const actions = new Map(plan?.items.map((i) => [i.section_id, i.action]) ?? [])
  const { data: progress } = useProgress(readingId)
  const tickSection = useTickSection(readingId)
  const tickGoal = useTickGoal(readingId)
  const state = new Map(progress?.sections.map((x) => [x.section_id, x.state]) ?? [])
  const go = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })

  return (
    <nav className="w-60 shrink-0 overflow-y-auto border-r border-line px-5 py-5 text-sm" aria-label="Paper outline">
      <p className="mb-4 hint">Reading status <span className="ml-1 font-medium text-fg">{readingStatusLabel(status)}</span></p>
      {progress?.goal_progress != null && (
        <div className="mb-4">
          <GoalProgressBar value={progress.goal_progress} />
        </div>
      )}
      <h3 className="label mb-2">Sections</h3>
      <ul>
        {sections.map((s) => {
          const action = actions.get(s.id)
          const level = Math.max(s.level, 1)
          const top = level === 1
          const read = state.get(s.id) === 'read'
          const isCurrent = current === s.id
          // Hierarchy by size: sections 14px, subsections 12px, deeper 11px; numbers lighter than titles.
          const size = top ? 'text-sm' : level === 2 ? 'text-xs' : 'text-[11px]'
          const spacing = top ? 'mt-2.5 first:mt-0' : 'mt-1'
          const tone = action === 'skip' ? 'text-muted' : top ? 'text-fg' : 'text-muted'
          return (
            <li key={s.id} className={`group/sec flex items-baseline gap-1.5 ${spacing} ${size}`}>
              <span className="w-3 shrink-0 text-center text-xs" title={top && action ? ACTION_LABEL[action] : undefined}>
                {plan && top && action ? ACTION_ICON[action] : ''}
              </span>
              <button
                onClick={() => go(s.id)}
                style={{ paddingLeft: (level - 1) * 10 }}
                className={`min-w-0 flex-1 text-left leading-snug hover:underline ${tone} ${isCurrent ? 'font-bold text-fg underline underline-offset-2' : top ? 'font-medium' : ''}`}
              >
                {s.number && <span className={`mr-1 ${isCurrent ? '' : 'text-muted'}`}>{s.number}</span>} <span>{s.title}</span>
                {top && read && (
                  <span className="ml-1 text-muted" aria-label="read">
                    ✓
                  </span>
                )}
              </button>
              {top && progress && (
                <button
                  type="button"
                  className="shrink-0 px-1 text-xs text-muted opacity-0 hover:text-fg focus:opacity-100 group-hover/sec:opacity-100"
                  title={read ? 'Mark as not read' : 'Mark as read'}
                  aria-label={`${read ? 'Mark as not read' : 'Mark as read'}: ${s.title}`}
                  onClick={() => tickSection.mutate({ sectionId: s.id, done: !read })}
                >
                  {read ? '↺' : '✓'}
                </button>
              )}
            </li>
          )
        })}
      </ul>
      {plan && <p className="mt-2 hint">★ read · ◐ skim · ○ optional · – skip · ✓ done</p>}
      {figures.length > 0 && (
        <>
          <hr className="my-4 border-line-soft" />
          <h3 className="label mb-2">Figures</h3>
          <ul className="space-y-1 text-xs">
            {figures.map((f) => (
              <li key={f.id} className="pl-[1.125rem]">
                <button onClick={() => go(f.id)} className="text-left hover:underline">
                  {f.label}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {!!progress?.goal_items.length && (
        <>
          <hr className="my-4 border-line-soft" />
          <h3 className="label mb-2">Reading goals</h3>
          <ul className="space-y-1 text-xs">
            {progress.goal_items.map((g, i) => (
              <li key={g.text}>
                <label className="flex cursor-pointer items-start gap-1.5">
                  <input type="checkbox" className="mt-0.5 accent-[var(--fg)]" checked={g.done} onChange={(e) => tickGoal.mutate({ index: i, done: e.target.checked })} />
                  <span className={g.done ? 'text-muted line-through' : ''}>{g.text}</span>
                </label>
              </li>
            ))}
          </ul>
        </>
      )}
      <hr className="my-4 border-line-soft" />
      <button className="btn btn-sm w-full" onClick={onDone}>
        {status === 'done' ? 'Go to Review →' : 'Mark complete → Review'}
      </button>
    </nav>
  )
}
