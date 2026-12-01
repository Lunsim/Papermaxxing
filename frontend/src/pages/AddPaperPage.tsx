import { useRef, useState, type DragEvent, type FormEvent } from 'react'
import { PageHeader } from '../components/ui/PageHeader'
import { ErrorState } from '../components/ui/States'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap, type Paper } from '../api/client'
import { AbstractPreview } from '../components/plan/AbstractPreview'
import { PaperSettingsForm } from '../components/plan/PaperSettingsForm'
import { PlanEditor } from '../components/plan/PlanEditor'
import { Thumb } from '../components/Thumb'
import { Segmented } from '../components/ui/controls'
import { isProcessing, keys, useAddLink, useAiStatus, useJobStream, usePaper, useRetry, useUpload } from '../lib/papers'
import { usePrefs } from '../lib/prefs'
import { type Plan, type ReadingSettings, usePlanPreview, useReadingDefaults, useStartReading } from '../lib/reading'

/**
 * Add a paper (PLAN.md §5.4). M1: step 1 (upload / link) + "What is this paper?"
 * (TLDR with the abstract). Step 2 settings and the reading plan arrive in M2.
 */
export function AddPaperPage() {
  const [params, setParams] = useSearchParams()
  const paperId = params.get('paper') ? Number(params.get('paper')) : null
  const { data: paper, isError: paperError, error: paperErr, refetch: refetchPaper } = usePaper(paperId)
  const navigate = useNavigate()
  const ready = paper?.status === 'ready'
  const alreadyReading = !!paper?.reading_id

  const setPaper = (p: Paper) => setParams({ paper: String(p.id) }, { replace: true })

  return (
    <>
      <PageHeader title="Add a paper" subtitle="Add the paper, see what it's about, then tell us what you want from it." back={{ to: '/', label: 'Back to library' }} />

      <div className="flex flex-col gap-4 lg:flex-row lg:items-start">
        <div className="flex min-w-0 flex-1 flex-col gap-4">
          <section className="box">
            <h3 className="mb-3 font-bold">1. Paper</h3>
            {paperError && (
              <ErrorState title="Couldn't load this paper" error={paperErr} onRetry={() => refetchPaper()}>
                <button className="link" onClick={() => setParams({}, { replace: true })}>
                  Add a different paper
                </button>
              </ErrorState>
            )}
            {!paper && !paperError && <PaperInput onAdded={setPaper} />}
            {paper && <PaperCard paper={paper} onReplace={() => setParams({}, { replace: true })} />}
          </section>
          {paper && <AboutCard paper={paper} />}
          {!ready && (
            <section className="box border-dashed text-muted">
              <h3 className="mb-1 font-bold text-fg">2. For this paper</h3>
              <p className="hint">Available once the paper is added.</p>
            </section>
          )}
        </div>
        {!ready && (
          <aside className="flex w-full flex-col gap-3 lg:w-[400px]">
            <div className="box bg-surface">
              <h3 className="font-bold">Your reading plan</h3>
              <p className="mt-2 hint">Appears here once the paper is processed, based on your answers in step 2.</p>
            </div>
            <button className="btn-primary w-full" disabled>
              Start reading →
            </button>
          </aside>
        )}
      </div>

      {ready && paper && !alreadyReading && <SetupForPaper paper={paper} />}
      {ready && paper && alreadyReading && (
        <div className="mt-4 flex justify-end">
          <button className="btn-primary" onClick={() => navigate(`/read/${paper.reading_id}`)}>
            Continue reading →
          </button>
        </div>
      )}
    </>
  )
}

/** Step 2 + the live reading plan / preview (PLAN.md §5.4). */
function SetupForPaper({ paper }: { paper: Paper }) {
  const { data: defaults } = useReadingDefaults(paper.id)
  const { data: prefs } = usePrefs()
  const [edited, setEdited] = useState<ReadingSettings | null>(null)
  const settings = edited ?? defaults
  const plan = usePlanPreview(paper.id, settings)
  const [planEdits, setPlanEdits] = useState<Plan | null>(null)
  const [tab, setTab] = useState<'plan' | 'preview'>('plan')
  const start = useStartReading()
  const navigate = useNavigate()

  if (!settings) return <p className="mt-4 hint">Loading your defaults…</p>
  const shownPlan = planEdits ?? plan.data

  function onStart() {
    start.mutate(
      { paper_id: paper.id, settings: settings!, plan: shownPlan ?? null },
      { onSuccess: (r) => navigate(`/read/${r.id}`) },
    )
  }

  return (
    <div className="mt-4 flex flex-col gap-4 lg:flex-row lg:items-start">
      <section className="box min-w-0 flex-1">
        <h3 className="mb-4 font-bold">2. For this paper</h3>
        <PaperSettingsForm
          paperId={paper.id}
          settings={settings}
          prefs={prefs?.data}
          onChange={(s) => {
            setEdited(s)
            setPlanEdits(null) // new answers -> fresh suggested plan
          }}
        />
      </section>

      <aside className="flex w-full flex-col gap-3 lg:sticky lg:top-6 lg:w-[400px]">
        <div className="box bg-surface">
          <div className="mb-3 flex items-center gap-2">
            <h3 className="flex-1 font-bold">Your reading plan</h3>
            <Segmented
              label="Plan or preview"
              size="sm"
              options={[
                { value: 'plan', label: 'Plan' },
                { value: 'preview', label: 'Preview' },
              ]}
              value={tab}
              onChange={setTab}
            />
          </div>
          {paper.tldr && <p className="mb-3 border-l-2 border-line pl-2 text-sm">{paper.tldr}</p>}
          {tab === 'plan' ? (
            <>
              <p className="mb-2 hint">Based on your answers. You can still read in any order.</p>
              {shownPlan ? (
                <PlanEditor
                  plan={shownPlan}
                  budget={settings.time_budget}
                  onChange={setPlanEdits}
                  loading={plan.isFetching}
                  edited={!!planEdits}
                  onRegenerate={planEdits ? () => setPlanEdits(null) : () => plan.refetch()}
                />
              ) : plan.isError ? (
                <ErrorState title="Couldn't make a plan" error={plan.error} onRetry={() => plan.refetch()} />
              ) : (
                <p className="hint">Making a plan for you…</p>
              )}
            </>
          ) : (
            <AbstractPreview paperId={paper.id} settings={settings} prefs={prefs?.data} />
          )}
          <div className="mt-4 flex items-center gap-2 border-t border-line-soft pt-3">
            <span className="flex-1 text-xs">Progress bar tracks</span>
            <Segmented
              label="Progress bar tracks"
              size="sm"
              options={[
                { value: 'goal', label: 'My goal' },
                { value: 'paper', label: 'Whole paper' },
                { value: 'hidden', label: 'Hide' },
              ]}
              value={settings.progress_measure}
              onChange={(progress_measure) => setEdited({ ...settings, progress_measure })}
            />
          </div>
        </div>
        <button className="btn-primary w-full" disabled={start.isPending || !shownPlan} onClick={onStart}>
          {start.isPending ? 'Starting…' : 'Start reading →'}
        </button>
        {start.isError && <p className="text-danger">{(start.error as Error).message}</p>}
      </aside>
    </div>
  )
}

function PaperInput({ onAdded }: { onAdded: (p: Paper) => void }) {
  const [link, setLink] = useState('')
  const [dragging, setDragging] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)
  const addLink = useAddLink()
  const upload = useUpload()
  const error = (addLink.error ?? upload.error) as Error | null
  const busy = addLink.isPending || upload.isPending
  const { data: sources } = useQuery({ queryKey: ['paper-sources'], staleTime: Infinity, queryFn: () => unwrap(api.GET('/api/papers/sources')) as Promise<{ allowed: string[] }> })
  const allowed = new Set(sources?.allowed ?? ['arxiv'])
  const arxivOnly = !allowed.has('doi') && !allowed.has('pdf_url')

  function onFile(file: File | undefined) {
    if (!file) return
    upload.mutate(file, { onSuccess: onAdded })
  }
  function onDrop(e: DragEvent) {
    e.preventDefault()
    setDragging(false)
    onFile(e.dataTransfer.files[0])
  }
  function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (link.trim()) addLink.mutate(link.trim(), { onSuccess: onAdded })
  }

  return (
    <>
      {allowed.has('upload') && (
      <div
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={`mb-3 border border-dashed border-line px-5 py-7 text-center transition-colors ${dragging ? 'bg-surface' : ''}`}
      >
        <p className="font-bold">{upload.isPending ? 'Uploading…' : 'Drop a PDF here'}</p>
        <p className="hint">
          or{' '}
          <button type="button" className="link" onClick={() => fileRef.current?.click()} disabled={busy}>
            browse files
          </button>
        </p>
        <input ref={fileRef} type="file" accept="application/pdf,.pdf" hidden onChange={(e) => onFile(e.target.files?.[0])} />
      </div>
      )}
      <form onSubmit={onSubmit} className="flex gap-3">
        <input
          className="input"
          placeholder={arxivOnly ? 'Paste an arXiv link or ID, e.g. arxiv.org/abs/1706.03762' : 'Paste an arXiv or DOI link'}
          value={link}
          onChange={(e) => setLink(e.target.value)}
          disabled={busy}
          aria-label="arXiv or DOI link"
        />
        <button className="btn" disabled={busy || !link.trim()}>
          {addLink.isPending ? 'Adding…' : 'Add'}
        </button>
      </form>
      {arxivOnly && <p className="mt-2 hint">Only arXiv papers for now — other sources are coming later.</p>}
      {error && (
        <p role="alert" className="mt-3 border border-danger px-3 py-2 text-danger">
          {error.message}
        </p>
      )}
    </>
  )
}

function PaperCard({ paper, onReplace }: { paper: Paper; onReplace: () => void }) {
  const processing = isProcessing(paper)
  const job = useJobStream(paper.job_id, processing)
  const retry = useRetry()
  const failed = paper.status === 'failed'
  const pct = Math.round((job?.progress ?? 0) * 100)

  return (
    <div className="flex items-start gap-4 border border-line p-3">
      <Thumb paper={paper} size="h-12 w-9" />
      <div className="min-w-0 flex-1">
        <p className="font-bold">{paper.title || (processing ? 'Looking up the paper…' : 'Untitled paper')}</p>
        <p className="hint">
          {[
            paper.authors?.length ? paper.authors.slice(0, 3).join(', ') + (paper.authors.length > 3 ? ' et al.' : '') : null,
            paper.year,
            paper.page_count ? `${paper.page_count} pages` : null,
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
        {processing && (
          <div className="mt-2">
            <div className="h-1.5 w-full border border-line">
              <div className="h-full bg-inverse-bg transition-[width] duration-500" style={{ width: `${Math.max(pct, 3)}%` }} />
            </div>
            <p className="mt-1 hint">{job?.message ?? 'Starting…'}</p>
          </div>
        )}
        {failed && (
          <div className="mt-2">
            <p className="text-danger">{paper.error ?? 'Processing failed.'}</p>
            <div className="mt-2 flex gap-2">
              <button className="btn btn-sm" onClick={() => retry.mutate(paper.id)} disabled={retry.isPending}>
                Retry
              </button>
              <button className="btn btn-sm" onClick={onReplace}>
                Try a different file or link
              </button>
            </div>
          </div>
        )}
      </div>
      {paper.status === 'ready' && <span className="hint whitespace-nowrap">✓ Added</span>}
      {!processing && (
        <button className="hint link whitespace-nowrap" onClick={onReplace}>
          Change
        </button>
      )}
    </div>
  )
}

/** "What is this paper?" — TLDR on top, the full abstract right below (PLAN.md §5.4 step 1.5). */
function AboutCard({ paper }: { paper: Paper }) {
  const [expanded, setExpanded] = useState(true)
  const ai = useAiStatus()
  const processing = isProcessing(paper)
  const qc = useQueryClient()
  // Papers added before AI was configured have no TLDR: write one now.
  const backfill = useQuery({
    queryKey: ['ensure-tldr', paper.id],
    enabled: paper.status === 'ready' && !paper.tldr && !!ai.data?.enabled,
    staleTime: Infinity,
    retry: false,
    queryFn: async () => {
      const p = await unwrap(api.POST('/api/papers/{paper_id}/tldr', { params: { path: { paper_id: paper.id } } }))
      qc.setQueryData(keys.paper(p.id), p)
      return p
    },
  })
  const long = (paper.abstract?.length ?? 0) > 900

  if (!paper.tldr && !paper.abstract && processing) {
    return (
      <section className="box">
        <h3 className="font-bold">What is this paper?</h3>
        <p className="mt-2 hint">Fetching the TLDR and abstract…</p>
      </section>
    )
  }

  return (
    <section className="box">
      <h3 className="mb-2 font-bold">What is this paper?</h3>
      {paper.tldr ? (
        <div className="mb-3">
          <span className="mb-1 inline-block border border-line px-1.5 label">
            TLDR · {paper.tldr_source === 'ai' ? 'AI-generated' : 'from Semantic Scholar'}
          </span>
          <p className="text-base font-bold leading-snug">{paper.tldr}</p>
        </div>
      ) : (
        !processing &&
        (backfill.isFetching ? (
          <p className="mb-3 hint">Writing a TLDR…</p>
        ) : (
          <p className="mb-3 hint">
            No TLDR available
            {ai.data && !ai.data.enabled ? ` (AI isn't set up yet: ${ai.data.reason})` : ''}.
          </p>
        ))
      )}
      {paper.abstract ? (
        <>
          <p className="mb-1 text-xs font-bold uppercase tracking-wide text-muted">Abstract</p>
          <p className={`text-muted ${long && !expanded ? 'line-clamp-4' : ''}`}>{paper.abstract}</p>
          {long && (
            <button className="mt-1 hint link" onClick={() => setExpanded((e) => !e)}>
              {expanded ? 'Show less' : 'Show more'}
            </button>
          )}
        </>
      ) : (
        !processing && <p className="hint">No abstract found.</p>
      )}
    </section>
  )
}
