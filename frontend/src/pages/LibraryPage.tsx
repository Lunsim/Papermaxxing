import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, unwrap } from '../api/client'
import { PageHeader } from '../components/ui/PageHeader'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/States'
import { NOTE_LABEL_TEXT } from '../lib/interactions'
import { useDebounced } from '../lib/reading'
import { Link, useNavigate } from 'react-router-dom'
import type { Reading } from '../api/client'
import { ProgressBar } from '../components/ProgressBar'
import { Thumb } from '../components/Thumb'
import { isProcessing, useReadings, useRemoveReading } from '../lib/papers'

/** Library (PLAN.md §5.3), matching the Figma rows. */
export function LibraryPage() {
  const { data: readings, isPending, isError, error, refetch } = useReadings()
  const [q, setQ] = useState('')
  const query = useDebounced(q.trim(), 250)
  const searching = query.length >= 2
  const navigate = useNavigate()
  const inProgress = readings?.filter((r) => r.status === 'in_progress').length ?? 0

  return (
    <>
      <PageHeader
        title="My library"
        subtitle={readings ? `${readings.length} paper${readings.length === 1 ? '' : 's'} · ${inProgress} in progress` : undefined}
        actions={
          <>
            <div className="relative">
              <input
                className="input w-72 pr-8"
                placeholder="Search papers, notes and conversations"
                value={q}
                onChange={(e) => setQ(e.target.value)}
                onKeyDown={(e) => e.key === 'Escape' && setQ('')}
                aria-label="Search papers, notes and conversations"
              />
              {q && (
                <button className="absolute right-2 top-1/2 -translate-y-1/2 px-1 text-muted hover:text-fg" aria-label="Clear search" onClick={() => setQ('')}>
                  ✕
                </button>
              )}
            </div>
            <button className="btn-primary" onClick={() => navigate('/add')}>
              + Add paper
            </button>
          </>
        }
      />

      <p className="mb-3 hint">AI can be wrong. Check important details against the original paper.</p>
      {searching ? (
        <SearchResults q={query} onClear={() => setQ('')} />
      ) : (
        <>
          {isPending && <LoadingState label="Loading your library…" />}
          {isError && <ErrorState title="Couldn't load your library" error={error} onRetry={() => refetch()} />}
          {readings && readings.length === 0 && <EmptyLibrary onAdd={() => navigate('/add')} />}
          {readings && readings.length > 0 && (
            <ul className="border border-line">
              {readings.map((r) => (
                <LibraryRow key={r.id} reading={r} />
              ))}
            </ul>
          )}
        </>
      )}
    </>
  )
}

/** Results for papers, notes and conversations; each links to the right place in the reader. */
function SearchResults({ q, onClear }: { q: string; onClear: () => void }) {
  const { data, isPending, isError, error, refetch } = useQuery({
    queryKey: ['search', q],
    queryFn: () => unwrap(api.GET('/api/search', { params: { query: { q } } })),
  })
  if (isPending) return <LoadingState label="Searching…" />
  if (isError) return <ErrorState title="Search failed" error={error} onRetry={() => refetch()} />
  const total = data.papers.length + data.notes.length + data.conversations.length
  if (total === 0)
    return (
      <EmptyState title={`Nothing matches “${q}”`} action={<button className="btn btn-sm" onClick={onClear}>Clear search</button>}>
        Search looks in paper titles, authors and abstracts, your notes, and your conversations with the AI.
      </EmptyState>
    )
  const group = (title: string, n: number, children: React.ReactNode) =>
    n > 0 && (
      <section className="mb-6">
        <h2 className="section-title">
          {title} <span className="font-normal text-muted">· {n}</span>
        </h2>
        <ul className="border border-line">{children}</ul>
      </section>
    )
  const row = 'block border-b border-line px-4 py-2.5 last:border-b-0 hover:bg-surface'
  return (
    <>
      {group(
        'Papers',
        data.papers.length,
        data.papers.map((h) => (
          <li key={h.reading_id}>
            <Link className={row} to={`/read/${h.reading_id}`}>
              <b>{h.title}</b>
              <span className="block text-sm text-muted">{h.snippet}</span>
            </Link>
          </li>
        )),
      )}
      {group(
        'Notes',
        data.notes.length,
        data.notes.map((h) => (
          <li key={h.note_id}>
            <Link className={row} to={`/read/${h.reading_id}${h.figure_id ? `?ref=fig:${h.figure_id}` : h.sentence_ids.length ? `?ref=${h.sentence_ids.join(',')}` : ''}`}>
              <span className="label">
                {NOTE_LABEL_TEXT[h.label] ?? h.label} · {h.paper_title}
              </span>
              <span className="block">{h.snippet}</span>
            </Link>
          </li>
        )),
      )}
      {group(
        'Conversations',
        data.conversations.length,
        data.conversations.map((h) => (
          <li key={h.thread_id}>
            <Link className={row} to={`/read/${h.reading_id}?thread=${h.thread_id}`}>
              <span className="label">{h.paper_title}</span>
              <b className="block">{h.title}</b>
              <span className="block text-sm text-muted">{h.snippet}</span>
            </Link>
          </li>
        )),
      )}
    </>
  )
}

function LibraryRow({ reading: r }: { reading: Reading }) {
  const remove = useRemoveReading()
  const p = r.paper
  const processing = isProcessing(p)
  const failed = p.status === 'failed'
  const done = r.status === 'done'

  const subtitle = failed
    ? 'Processing failed — open to retry'
    : processing
      ? 'Processing…'
      : r.status === 'not_started'
        ? 'Not started'
        : r.current_section_title
          ? `Stopped at ${r.current_section_title}`
          : 'In progress'

  const action = failed || processing ? { label: 'Open', to: `/add?paper=${p.id}` } : done
    ? { label: 'Review', to: `/review?reading=${r.id}` }
    : { label: r.status === 'not_started' ? 'Start' : 'Continue', to: `/read/${r.id}` }

  return (
    <li className="group flex items-center gap-4 border-b border-line p-3.5 last:border-b-0">
      <Thumb paper={p} />
      <div className="min-w-0 flex-1">
        <Link to={action.to} className="block truncate font-bold hover:underline">
          {p.title || 'Untitled paper'}
        </Link>
        <p className="truncate hint">
          {[p.authors?.slice(0, 3).join(', ') + (p.authors && p.authors.length > 3 ? ' et al.' : ''), p.year]
            .filter(Boolean)
            .join(' · ')}
        </p>
        <p className={`hint ${failed ? 'text-danger' : ''}`}>{subtitle}</p>
      </div>
      {!processing && !failed && (done || r.progress_label) && (
        <div className="flex flex-col items-start">
          <ProgressBar value={done ? 1 : r.progress} label={done ? 'Done' : undefined} />
          {!done && <span className="mt-0.5 text-[11px] text-muted">{r.progress_label.split(' · ')[0]}</span>}
        </div>
      )}
      <Link to={action.to} className="btn w-[104px]">
        {action.label}
      </Link>
      <button
        className="invisible px-1 text-muted hover:text-fg group-hover:visible focus:visible"
        title="Remove from library"
        aria-label={`Remove ${p.title ?? 'paper'} from library`}
        onClick={() => {
          if (confirm(`Remove “${p.title ?? 'this paper'}” from your library?`)) remove.mutate(r.id)
        }}
      >
        ✕
      </button>
    </li>
  )
}

function EmptyLibrary({ onAdd }: { onAdd: () => void }) {
  return (
    <div className="flex flex-col items-center gap-3 border border-dashed border-line px-6 py-16 text-center">
      <div className="flex h-14 w-11 items-center justify-center border border-line bg-surface text-xs text-muted">PDF</div>
      <h2 className="section-title mb-0">Add your first paper</h2>
      <p className="max-w-sm text-muted">
        Paste an arXiv link. You'll see the TLDR and abstract, choose what you want from the paper, and get a reading plan.
      </p>
      <button className="btn-primary" onClick={onAdd}>
        + Add paper
      </button>
    </div>
  )
}
