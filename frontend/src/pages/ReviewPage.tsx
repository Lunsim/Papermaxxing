/**
 * Review (Figma + PLAN.md §5.6): pick a paper and a scope, then small activities —
 * Sum up (recall the big picture) and Quiz (3 questions at a time, spaced repetition) in
 * separate tabs with their purpose explained, plus notes and concepts.
 */
import { useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { PageHeader } from '../components/ui/PageHeader'
import { EmptyState, ErrorState, LoadingState } from '../components/ui/States'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { buildIndex, type SourceIndex } from '../components/reader/SourceIndex'
import { Segmented } from '../components/ui/controls'
import { NOTE_LABEL_TEXT } from '../lib/interactions'
import { useReading, useSource } from '../lib/papers'
import {
  answerQuestion,
  nextQuestions,
  useCompare,
  useDue,
  useOverview,
  useRemind,
  useReviewNotes,
  useSavedQuestions,
  useSetQuestionSaved,
  type AnswerOut,
  type CompareOut,
  type QuizQuestion,
} from '../lib/review'
import { toast } from '../lib/toast'

export function ReviewPage() {
  const [params, setParams] = useSearchParams()
  const { data: due, isError, error, refetch } = useDue()
  const readingId = params.get('reading') ? Number(params.get('reading')) : (due?.[0]?.reading_id ?? null)

  if (isError) return <ErrorState title="Couldn't load your review" error={error} onRetry={() => refetch()} />
  if (due && due.length === 0) {
    return (
      <>
        <PageHeader title="Review" />
        <EmptyState title="Nothing to review yet" action={<Link to="/add" className="btn-primary">+ Add paper</Link>}>
          Add a paper and read it first; your notes, quizzes and summaries will show up here.
        </EmptyState>
      </>
    )
  }
  if (!readingId) return <LoadingState />
  return <ReviewFor key={readingId} readingId={readingId} due={due ?? []} onPick={(id) => setParams({ reading: String(id) })} />
}

function ReviewFor({ readingId, due, onPick }: { readingId: number; due: { reading_id: number; paper_title: string; status: string; due_questions: number; reminder_due: string | null }[]; onPick: (id: number) => void }) {
  const { data: reading } = useReading(readingId)
  const { data: source } = useSource(reading?.paper.id)
  const { data: ov, isError: ovError, error: ovErr, refetch: refetchOv } = useOverview(readingId)
  const idx = useMemo(() => (source ? buildIndex(source, []) : null), [source])
  const [scope, setScope] = useState('paper')
  const [tab, setTab] = useState<'sumup' | 'quiz'>('quiz')
  const remind = useRemind(readingId)

  const sections = source?.sections.filter((s) => s.level <= 1 && s.id !== 'sec-front') ?? []
  const concepts = ov?.concepts ?? []
  const scopeKind = scope.split(':')[0]
  const statusText = reading ? (reading.status === 'done' ? 'Done' : reading.status === 'in_progress' ? 'In progress' : 'Not started') : ''

  return (
    <>
      <PageHeader
        title="Review"
        subtitle={ov?.paper_title}
        actions={
          <Link to={`/read/${readingId}`} className="btn">
            Open reader ↗
          </Link>
        }
      />

      {ovError && (
        <div className="mb-4">
          <ErrorState title="Couldn't load this paper's review" error={ovErr} onRetry={() => refetchOv()} />
        </div>
      )}
      <label className="mb-1 block font-bold">Choose a paper</label>
      <select className="input mb-1 max-w-xl" value={readingId} onChange={(e) => onPick(Number(e.target.value))} aria-label="Choose a paper">
        {due.map((d) => (
          <option key={d.reading_id} value={d.reading_id}>
            {d.paper_title}
            {d.due_questions ? ` — ${d.due_questions} due` : ''}
          </option>
        ))}
      </select>
      <p className="mb-5 hint">
        {statusText}
        {ov?.reminder_due && ` · reminder ${new Date(ov.reminder_due).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}`}
      </p>

      {/* Scope: what to review */}
      <div className="mb-5 flex flex-wrap items-center gap-2">
        <span className="font-bold">Review</span>
        <Segmented
          label="Review scope"
          options={[
            { value: 'paper', label: 'Whole paper' },
            { value: 'section', label: 'A section' },
            { value: 'concept', label: 'A concept', disabled: concepts.length === 0 },
            { value: 'goal', label: 'My goal' },
          ]}
          value={scopeKind}
          onChange={(k) => setScope(k === 'section' ? `section:${sections[0]?.id ?? ''}` : k === 'concept' ? `concept:${concepts[0]?.term ?? ''}` : k)}
        />
        {scopeKind === 'section' && (
          <select className="border border-line bg-bg px-2 py-1" aria-label="Section" value={scope} onChange={(e) => setScope(e.target.value)}>
            {sections.map((s) => (
              <option key={s.id} value={`section:${s.id}`}>
                {s.number ? `${s.number} ${s.title}` : s.title}
              </option>
            ))}
          </select>
        )}
        {scopeKind === 'concept' && (
          <select className="border border-line bg-bg px-2 py-1" aria-label="Concept" value={scope} onChange={(e) => setScope(e.target.value)}>
            {concepts.map((c) => (
              <option key={c.term} value={`concept:${c.term}`}>
                {c.term}
              </option>
            ))}
          </select>
        )}
        {ov && concepts.length === 0 && <p className="w-full hint">No concepts have been extracted for this paper yet.</p>}
      </div>

      {/* Sum up | Quiz: separate, each explains its purpose */}
      <div role="tablist" className="mb-0 inline-flex border border-line">
        {(
          [
            ['quiz', 'Quiz'],
            ['sumup', 'Sum it up'],
          ] as const
        ).map(([id, label]) => (
          <button key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)} className={`border-r border-line px-5 py-2 last:border-r-0 ${tab === id ? 'bg-inverse-bg text-inverse-fg' : 'hover:bg-surface'}`}>
            {label}
            {id === 'quiz' && ov?.due_questions ? ` · ${ov.due_questions} due` : ''}
          </button>
        ))}
      </div>
      <section className="box mb-8 border-t-0" role="tabpanel">
        {tab === 'quiz' ? (
          <Quiz key={scope} readingId={readingId} scope={scope} idx={idx} stats={ov} />
        ) : (
          <SumUp key={scope} readingId={readingId} scope={scope} idx={idx} last={scope === 'paper' ? (ov?.last_summary ?? null) : null} />
        )}
      </section>

      <Notes readingId={readingId} />

      {concepts.length > 0 && (
        <>
          <h2 className="section-title mt-8">Concepts from this paper</h2>
          <div className="flex flex-wrap gap-1.5">
            {concepts.map((c) => (
              <button key={c.term} className="chip" title={c.short_def} onClick={() => (setScope(`concept:${c.term}`), setTab('quiz'))}>
                {c.term}
                {c.also_in.length > 0 && <span className="ml-1 text-muted">· also in {c.also_in.join(', ')}</span>}
              </button>
            ))}
          </div>
          <p className="mt-1 hint">Click a concept to quiz yourself on it. Hover for a short definition.</p>
        </>
      )}

      <div className="mt-10 flex justify-end gap-2">
        <a className="btn" href={`/api/readings/${readingId}/notes/export.md`}>
          Export notes
        </a>
        <button className="btn-primary" disabled={remind.isPending} onClick={() => remind.mutate(3, { onSuccess: () => toast('Reminder set for 3 days from now') })}>
          Remind me in 3 days
        </button>
      </div>
    </>
  )
}

function SourceChip({ ids, readingId, idx }: { ids: string[]; readingId: number; idx: SourceIndex | null }) {
  if (!ids.length || !idx) return null
  return (
    <Link to={`/read/${readingId}?ref=${ids.join(',')}`} className="ml-1 text-xs text-muted underline">
      Read relevant section: {idx.sentenceLabel(ids[0]).split(' · ')[0]} ↗
    </Link>
  )
}

// ---------------------------------------------------------------- Quiz

function Quiz({ readingId, scope, idx, stats }: { readingId: number; scope: string; idx: SourceIndex | null; stats: { answered_questions: number; correct_rate: number | null } | undefined }) {
  const [onlyNotes, setOnlyNotes] = useState(false)
  const [round, setRound] = useState<QuizQuestion[] | null>(null)
  const [i, setI] = useState(0)
  const [choice, setChoice] = useState<number | null>(null)
  const [result, setResult] = useState<AnswerOut | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [savedView, setSavedView] = useState(false)
  const qc = useQueryClient()
  const savedQuestions = useSavedQuestions(readingId)
  const setSaved = useSetQuestionSaved(readingId)

  async function start(notes = onlyNotes) {
    setLoading(true)
    setError(null)
    try {
      const qs = await nextQuestions(readingId, scope, notes)
      setRound(qs)
      setI(0)
      setChoice(null)
      setResult(null)
      setSavedView(false)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  function revisitSaved() {
    setRound(savedQuestions.data ?? [])
    setI(0)
    setChoice(null)
    setResult(null)
    setSavedView(true)
  }

  function saveAndQuit() {
    setRound(null)
    setChoice(null)
    setResult(null)
    setSavedView(false)
    toast('Quiz saved. You can continue with these questions later.')
  }

  function toggleSaved() {
    if (!q) return
    setSaved.mutate(
      { itemId: q.id, saved: !q.saved },
      {
        onSuccess: (updated) => {
          setRound((questions) => questions?.map((question) => (question.id === updated.id ? updated : question)) ?? null)
          toast(updated.saved ? 'Question saved' : 'Question removed from saved questions')
        },
        onError: (e) => toast((e as Error).message),
      },
    )
  }

  async function checkAnswer() {
    if (!q || choice == null) return
    setResult(await answerQuestion(q.id, choice))
    qc.invalidateQueries({ queryKey: ['review', readingId] })
    qc.invalidateQueries({ queryKey: ['review-due'] })
  }

  const q = round?.[i]
  return (
    <>
      <div className="mb-4 space-y-1.5 text-sm">
        <p className="hint">
          <b className="text-fg">Check specific ideas.</b> You’ll get 3 questions at a time; missed questions return sooner.
        </p>
        {stats?.answered_questions ? (
          <p className="hint">
            Your progress: <b className="text-fg">{Math.round((stats.correct_rate ?? 0) * 100)}% right</b> · {stats.answered_questions} question{stats.answered_questions === 1 ? '' : 's'} answered
          </p>
        ) : null}
      </div>
      {!round && (
        <div className="flex flex-wrap items-center gap-3">
          <button className="btn-primary" disabled={loading} onClick={() => start()}>
            {loading ? 'Getting questions…' : 'Start 3 questions'}
          </button>
          <button className="btn" disabled={savedQuestions.isFetching || !savedQuestions.data?.length} onClick={revisitSaved}>
            Revisit saved questions{savedQuestions.data?.length ? ` (${savedQuestions.data.length})` : ''}
          </button>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={onlyNotes} onChange={(e) => setOnlyNotes(e.target.checked)} className="accent-[var(--fg)]" />
            Only questions made from my notes
          </label>
        </div>
      )}
      {error && <p className="mt-2 text-danger">{error}</p>}
      {round && round.length === 0 && (
        <p className="mt-2">
          {savedView
            ? 'No saved questions yet.'
            : onlyNotes
              ? 'No note-based questions are ready yet — make some from notes in the reader, or turn off the notes-only filter.'
              : 'No questions are ready right now. Questions you already answered are scheduled for later; you can return when they are due or revisit saved questions.'}{' '}
          <button className="link" onClick={() => setRound(null)}>
            Back
          </button>
        </p>
      )}
      {q && (
        <div>
          <div className="mb-1 flex items-center gap-2 hint">
            <p className="flex-1">
              {savedView ? 'Saved question' : `Question ${i + 1} of ${round!.length}`}
              {q.origin === 'notes' && ' · from your notes'}
            </p>
            <button className="text-lg leading-none text-muted hover:text-fg" aria-label={q.saved ? 'Remove from saved questions' : 'Save question'} title={q.saved ? 'Remove from saved questions' : 'Save question'} disabled={setSaved.isPending} onClick={toggleSaved}>
              {q.saved ? '★' : '☆'}
            </button>
          </div>
          <p className="mb-2 font-bold">{q.question}</p>
          <div className="space-y-1.5" role="radiogroup" aria-label="Answer options">
            {q.options.map((opt, j) => {
              const isAnswer = result && opt === result.answer
              const wrongPick = result && j === choice && !result.correct
              return (
                <label key={j} className={`flex cursor-pointer items-start gap-2 border px-3 py-1.5 ${isAnswer ? 'border-line font-bold' : wrongPick ? 'border-danger text-danger' : 'border-line-soft'}`}>
                  <input type="radio" name={`q-${q.id}`} disabled={!!result} checked={choice === j} onChange={() => setChoice(j)} className="mt-1 accent-[var(--fg)]" />
                  {opt}
                </label>
              )
            })}
          </div>
          {result ? (
            <div className="mt-3 border border-line bg-surface p-3">
              <p>
                {result.correct ? '✓ Correct.' : `✗ Not quite — the answer is “${result.answer}”.`} {result.explanation}
                <SourceChip ids={result.sources} readingId={readingId} idx={idx} />
              </p>
              <p className="mt-1 hint">You'll see this again in {result.next_review_days < 1.5 ? '1 day' : `${Math.round(result.next_review_days)} days`}.</p>
            </div>
          ) : null}
          <div className="mt-3 flex gap-2">
            {!result ? (
              <>
                <button className="btn-primary" disabled={choice == null} onClick={checkAnswer}>
                  Check
                </button>
                <button className="btn" onClick={saveAndQuit}>
                  Save & quit
                </button>
              </>
            ) : i + 1 < round!.length ? (
              <>
                <button className="btn-primary" onClick={() => (setI(i + 1), setChoice(null), setResult(null))}>
                  Next
                </button>
                <button className="btn" onClick={saveAndQuit}>
                  Save & quit
                </button>
              </>
            ) : savedView ? (
              <button className="btn" onClick={saveAndQuit}>
                Save & quit
              </button>
            ) : (
              <>
                <button className="btn-primary" disabled={loading} onClick={() => start()}>
                  {loading ? 'Getting questions…' : 'Another 3'}
                </button>
                <button className="btn" onClick={saveAndQuit}>
                  Save & quit
                </button>
              </>
            )}
          </div>
        </div>
      )}
    </>
  )
}

// ---------------------------------------------------------------- Sum up

function SumUp({ readingId, scope, idx, last }: { readingId: number; scope: string; idx: SourceIndex | null; last: CompareOut | null }) {
  const [text, setText] = useState('')
  const compare = useCompare(readingId)
  const result = compare.data ?? (text ? null : last)
  return (
    <>
      <p className="mb-3 hint">
        <b className="text-fg">Recall the big picture in your own words</b> — what problem, what idea, what results. Then compare with the key points to see what
        you missed.
      </p>
      <textarea className="input h-28" placeholder="What problem? Main idea? Results?" value={text} onChange={(e) => setText(e.target.value)} aria-label="Your summary" />
      <div className="mt-2">
        <button className="btn" disabled={compare.isPending || text.trim().length < 10} onClick={() => compare.mutate({ scope, text })}>
          {compare.isPending ? 'Comparing…' : 'Compare with AI'}
        </button>
      </div>
      {compare.isError && <p className="mt-2 text-danger">{(compare.error as Error).message}</p>}
      {result && (
        <div className="mt-3 border border-dashed border-line bg-surface p-3">
          <b>Key points</b>
          <ul className="mt-1 space-y-1">
            {result.key_points.map((k) => (
              <li key={k.text}>
                {k.covered ? '✓' : '✗'} {k.text}
                <SourceChip ids={k.src} readingId={readingId} idx={idx} />
              </li>
            ))}
          </ul>
          <p className="mt-2 text-sm">{result.feedback}</p>
          {!compare.data && <p className="mt-1 hint">(Your last comparison)</p>}
        </div>
      )}
    </>
  )
}

// ---------------------------------------------------------------- Notes

function Notes({ readingId }: { readingId: number }) {
  const { data: notes, isError, error, refetch } = useReviewNotes(readingId)
  const navigate = useNavigate()
  return (
    <>
      <h2 className="section-title">My notes</h2>
      {isError && <ErrorState title="Couldn't load your notes" error={error} onRetry={() => refetch()} />}
      {notes && notes.length === 0 && <p className="hint">No notes yet. Select text in the reader → Note.</p>}
      {notes && notes.length > 0 && (
        <ul className="border border-line">
          {notes.map((n) => (
            <li key={n.id} className="flex items-start gap-4 border-b border-line px-4 py-3 last:border-b-0">
              <span className="w-20 shrink-0 hint">
                {NOTE_LABEL_TEXT[n.label] ?? n.label}
                {n.where && <span className="block">{n.where}</span>}
              </span>
              <div className="min-w-0 flex-1 text-sm">
                {n.quote && <blockquote className="mb-1 border-l-2 border-line pl-2 italic text-muted">“{n.quote.length > 140 ? n.quote.slice(0, 140) + '…' : n.quote}”</blockquote>}
                {n.body}
              </div>
              {(n.anchor.sentence_ids?.length || n.anchor.figure_id) && (
                <button className="btn btn-sm shrink-0" onClick={() => navigate(`/read/${readingId}?ref=${n.anchor.figure_id ? `fig:${n.anchor.figure_id}` : n.anchor.sentence_ids!.join(',')}`)}>
                  Go to text
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  )
}
