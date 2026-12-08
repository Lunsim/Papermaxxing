/**
 * Right panel (Figma): AI help On/Off · Explain / Ask / Notes (PLAN.md §5.5).
 * Explain and Ask are saved conversations ("threads") so the reader can revisit and continue them.
 */
import { useEffect, useRef, useState } from 'react'
import {
  DEFAULT_ANSWER_CONTROLS,
  NOTE_LABELS,
  answerSettingsSummary,
  NOTE_LABEL_TEXT,
  refineNote,
  sendFeedback,
  useAcceptRefine,
  useAddNote,
  useDeleteNote,
  useNotes,
  useQuestionsFromNotes,
  useThread,
  useThreads,
  useUpdateNote,
  type Anchor,
  type AnswerSettings,
  type Controls,
  type Message,
  type Note,
} from '../../lib/interactions'
import { useAiStatus } from '../../lib/papers'
import { toast } from '../../lib/toast'
import type { useStreamingThread } from '../../lib/useStreamingThread'
import { ChipSelect, Segmented } from '../ui/controls'
import { Answer } from './Answer'
import { FigureRegionOutline } from './FigureRegionDialog'
import { MathText } from './MathText'
import { useReader } from './ReaderContext'
import { goToAnchor, showReference, useSourceIndex } from './SourceIndex'

type Stream = ReturnType<typeof useStreamingThread>
export type PanelTab = 'explain' | 'ask' | 'notes'

type Props = {
  tab: PanelTab
  setTab: (t: PanelTab) => void
  explain: Stream
  ask: Stream
  askAnchor: Anchor | null
  setAskAnchor: (a: Anchor | null) => void
  aiOn: boolean
  setAiOn: (v: boolean) => void
  controls: Controls
  defaults: AnswerSettings
  setControls: (c: Controls) => void
}

export function AiPanel(p: Props) {
  const ai = useAiStatus()
  const tabs: { id: PanelTab; label: string }[] = p.aiOn
    ? [
        { id: 'explain', label: 'Explain' },
        { id: 'ask', label: 'Ask' },
        { id: 'notes', label: 'Notes' },
      ]
    : [{ id: 'notes', label: 'Notes' }]
  const tab = p.aiOn ? p.tab : 'notes'
  return (
    <aside className="flex w-[22rem] shrink-0 flex-col border-l border-line" aria-label="AI help">
      <div className="px-5 pt-5">
        <div className="mb-4 flex items-center">
          <b className="flex-1">AI help</b>
          <Segmented
            label="AI help"
            size="sm"
            options={[
              { value: 'on', label: 'On' },
              { value: 'off', label: 'Off' },
            ]}
            value={p.aiOn ? 'on' : 'off'}
            onChange={(v) => p.setAiOn(v === 'on')}
          />
        </div>
        <div role="tablist" className="grid border border-line text-center" style={{ gridTemplateColumns: `repeat(${tabs.length}, 1fr)` }}>
          {tabs.map((t) => (
            <button
              key={t.id}
              role="tab"
              aria-selected={tab === t.id}
              onClick={() => p.setTab(t.id)}
              className={`border-r border-line py-1.5 last:border-r-0 ${tab === t.id ? 'bg-inverse-bg text-inverse-fg' : 'hover:bg-surface'}`}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-6 pt-4">
        {p.aiOn && ai.data && !ai.data.enabled && tab !== 'notes' && (
          <div role="alert" className="mb-3 border border-danger px-3 py-2 text-sm">
            <b className="text-danger">AI isn't available right now.</b> {ai.data.reason} Highlights and notes still work.
          </div>
        )}
        {tab === 'explain' && <ExplainTab {...p} />}
        {tab === 'ask' && <AskTab {...p} />}
        {tab === 'notes' && <NotesTab />}
        {!p.aiOn && <p className="mt-4 hint">AI help is off: no Explain, Ask, definitions or ✦ Expand. Highlights and notes still work.</p>}
      </div>
    </aside>
  )
}

// ---------------------------------------------------------------- controls

function effectiveControls(value: Controls, defaults: AnswerSettings): AnswerSettings {
  return {
    length: value.length ?? defaults.length,
    depth: value.depth ?? defaults.depth,
    external: value.external ?? defaults.external,
  }
}

function savedSettings(message: Message | undefined): AnswerSettings | null {
  const { length, depth, external } = message?.controls ?? {}
  if ((length === 'short' || length === 'medium' || length === 'long') &&
      (depth === 'intuitive' || depth === 'standard' || depth === 'technical') && typeof external === 'boolean') {
    return { length, depth, external }
  }
  return null
}

function ControlsRow({ value, defaults, onChange, compact, locked }: {
  value: Controls
  defaults: AnswerSettings
  onChange: (c: Controls) => void
  compact?: boolean
  locked?: boolean
}) {
  const [open, setOpen] = useState(!compact)
  const selected = effectiveControls(value, defaults)
  const hasOverrides = value.length != null || value.depth != null || value.external != null
  if (!open)
    return (
      <button className="mb-2 hint link" onClick={() => setOpen(true)}>
        Answer settings ▸ <span className="ml-1">{answerSettingsSummary(selected)}</span>
      </button>
    )
  return (
    <fieldset disabled={locked} className="mb-3 min-w-0 space-y-1.5 border border-line-soft p-2 text-xs">
      <div className="flex items-center gap-2">
        <span className="w-12 text-muted">Length</span>
        <Segmented
          label="Answer length"
          size="sm"
          options={[
            { value: 'short', label: 'Short' },
            { value: 'medium', label: 'Medium' },
            { value: 'long', label: 'Long' },
          ]}
          value={selected.length}
          onChange={(length) => onChange({ ...value, length })}
        />
      </div>
      <div className="flex items-center gap-2">
        <span className="w-12 text-muted">Depth</span>
        <Segmented
          label="Answer depth"
          size="sm"
          options={[
            { value: 'intuitive', label: 'Intuitive' },
            { value: 'standard', label: 'Standard' },
            { value: 'technical', label: 'Technical' },
          ]}
          value={selected.depth}
          onChange={(depth) => onChange({ ...value, depth })}
        />
      </div>
      <div className="flex items-center gap-2">
        <span className="w-12 text-muted">Sources</span>
        <Segmented
          label="Answer sources"
          size="sm"
          options={[
            { value: 'paper', label: 'Paper only' },
            { value: 'web', label: '+ Web' },
          ]}
          value={selected.external ? 'web' : 'paper'}
          onChange={(v) => onChange({ ...value, external: v === 'web' })}
        />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button className="hint link" disabled={!hasOverrides} onClick={() => onChange(DEFAULT_ANSWER_CONTROLS)}>
          Use my defaults
        </button>
        {compact && (
          <button className="hint link" onClick={() => setOpen(false)}>
            Hide
          </button>
        )}
      </div>
    </fieldset>
  )
}

// ---------------------------------------------------------------- shared message list

function MessageList({ messages, live, anchorFallback, showUser }: { messages: Message[]; live: Stream['live']; anchorFallback: Anchor | null; showUser: boolean }) {
  const reader = useReader()
  const addNote = useAddNote(reader.readingId)
  const { data: ai } = useAiStatus()
  const [voted, setVoted] = useState<Record<number, string>>({})
  return (
    <div className="space-y-3">
      {messages.map((m) => {
        const settings = savedSettings(m)
        return m.role === 'user' ? (
          showUser && (
            <div key={m.id} className="border border-line px-3 py-2 text-sm">
              <b>You:</b> {m.content}
            </div>
          )
        ) : (
          <div key={m.id} className="border border-line px-3 py-2.5">
            {m.status === 'done' && settings && (
              <p className="mb-1 hint" aria-label="Settings used for this answer">{answerSettingsSummary(settings)}</p>
            )}
            {m.status === 'error' ? <p className="text-danger">{m.content || 'Something went wrong.'}</p> : <Answer text={m.content} citations={m.citations} />}
            {m.status === 'aborted' && <p className="hint">(stopped)</p>}
            {m.status === 'done' && (
              <div className="mt-1 flex items-center gap-2 border-t border-line-soft pt-1.5 text-xs">
                {ai?.study_feedback && <span className="text-muted">Helpful to you?</span>}
                {ai?.study_feedback && (['helpful', 'not_helpful'] as const).map((v) => (
                  <button
                    key={v}
                    aria-pressed={voted[m.id] === v}
                    aria-label={v === 'helpful' ? 'Helpful' : 'Not helpful'}
                    className={`px-1 ${voted[m.id] === v ? 'bg-inverse-bg text-inverse-fg' : 'hover:bg-surface'}`}
                    onClick={() => {
                      setVoted({ ...voted, [m.id]: v })
                      sendFeedback({ target_type: 'message', target_id: String(m.id), value: v, reading_id: reader.readingId })
                    }}
                  >
                    {v === 'helpful' ? '👍' : '👎'}
                  </button>
                ))}
                <button
                  className="ml-auto link"
                  onClick={() =>
                    addNote.mutate(
                      { anchor: anchorFallback, label: 'key_idea', body: m.content.replace(/\s*\[S\d{4}(?:\s*,\s*S\d{4})*\]/g, ''), origin: 'ai' },
                      { onSuccess: () => toast('Saved to notes') },
                    )
                  }
                >
                  + Save to notes
                </button>
              </div>
            )}
          </div>
        )
      })}
      {live && (
        <div className="border border-line px-3 py-2.5" aria-live="polite">
          {live.error ? (
            <p className="text-danger">{live.error}</p>
          ) : live.text ? (
            <Answer text={live.text} />
          ) : (
            <p className="animate-pulse hint">{live.status ?? 'Thinking…'}</p>
          )}
        </div>
      )}
    </div>
  )
}

function AnchorQuote({ anchor, label }: { anchor: Anchor; label: string }) {
  const idx = useSourceIndex()
  const reader = useReader()
  const fig = anchor.figure_id ? idx.figures.get(anchor.figure_id) : undefined
  const where = fig ? (fig.label ?? 'Figure') : anchor.sentence_ids[0] ? idx.sentenceLabel(anchor.sentence_ids[0]).split(' · ')[0] : ''
  return (
    <>
      <p className="hint">
        {label}
        {where && (
          <button className="ml-1 link" onClick={() => goToAnchor(anchor, reader.citationDetail)}>
            {where}{anchor.figure_region ? ' · selected region' : ''} ↗
          </button>
        )}
      </p>
      {fig?.image ? (
        <div className="my-1 border-l-2 border-line pl-3">
          <div className="relative w-fit max-w-full">
            <img src={`/api/papers/${idx.source.paper_id}/figures/${fig.image}`} alt={anchor.figure_region ? `${where} with the selected region outlined` : where} className="block max-h-48 max-w-full bg-white" />
            {anchor.figure_region && <FigureRegionOutline region={anchor.figure_region} />}
          </div>
        </div>
      ) : (
        <blockquote className="my-1 border-l-2 border-line pl-3 text-sm italic text-muted">
          “<MathText text={anchor.term ?? anchor.quote} limit={220} />”
        </blockquote>
      )}
    </>
  )
}

// ---------------------------------------------------------------- Explain

function ExplainTab({ explain, controls, defaults, setControls, setTab, ask }: Props) {
  const reader = useReader()
  const { data: thread } = useThread(explain.threadId)
  const [followUp, setFollowUp] = useState('')
  const anchor = (thread?.anchor ?? null) as Anchor | null

  const latestAnswer = thread?.messages.filter((m) => m.role === 'assistant' && m.status === 'done').at(-1)
  const applied = savedSettings(latestAnswer)
  const selected = effectiveControls(controls, defaults)
  const settingsChanged = applied != null &&
    (applied.length !== selected.length || applied.depth !== selected.depth || applied.external !== selected.external)

  const send = (variant: 'simpler' | 'example' | 'technical' | 'rerun') =>
    explain.threadId && explain.start(`/api/threads/${explain.threadId}/messages`, { content: '', variant, controls })

  return (
    <>
      {anchor && <AnchorQuote anchor={anchor} label="You selected:" />}
      <ControlsRow value={controls} defaults={defaults} onChange={setControls} locked={explain.busy} />
      {explain.threadId ? (
        <button className="btn btn-sm mb-3" disabled={explain.busy || !(settingsChanged || !applied || explain.live?.error)} onClick={() => send('rerun')}>
          Regenerate
        </button>
      ) : !explain.live && (
        <p className="mb-3 hint">Select text and choose <b>Explain</b> to use these settings.</p>
      )}
      <MessageList messages={(thread?.messages ?? []).filter((m) => m.role === 'assistant')} live={explain.live} anchorFallback={anchor} showUser={false} />
      {thread && !explain.busy && (
        <>
          <div className="mt-3 flex flex-wrap gap-1.5">
            <button className="btn btn-sm" onClick={() => send('simpler')}>
              Simpler
            </button>
            <button className="btn btn-sm" onClick={() => send('example')}>
              Give an example
            </button>
            <button className="btn btn-sm" onClick={() => send('technical')}>
              More technical
            </button>
          </div>
          <hr className="my-4 border-line-soft" />
          <p className="mb-1 hint">Follow-up question</p>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              if (!followUp.trim() || !explain.threadId || explain.busy) return
              // Continue the same conversation in the Ask tab.
              ask.setThreadId(explain.threadId)
              ask.start(`/api/threads/${explain.threadId}/messages`, { content: followUp.trim(), controls })
              setFollowUp('')
              setTab('ask')
            }}
          >
            <input className="input" placeholder="Ask about this part…" value={followUp} onChange={(e) => setFollowUp(e.target.value)} aria-label="Follow-up question" />
          </form>
        </>
      )}
      {reader.aiOn && explain.busy && (
        <button className="mt-2 hint link" onClick={explain.stop}>
          Stop
        </button>
      )}
    </>
  )
}

// ---------------------------------------------------------------- Ask

function AskTab({ ask, askAnchor, setAskAnchor, controls, defaults, setControls }: Props) {
  const reader = useReader()
  const { data: threads } = useThreads(reader.readingId)
  const { data: thread } = useThread(ask.threadId)
  const [q, setQ] = useState('')
  const question = useRef<HTMLTextAreaElement>(null)
  const anchor = ask.threadId ? ((thread?.anchor ?? null) as Anchor | null) : askAnchor
  const selectedRegion = !ask.threadId && askAnchor?.figure_region
  useEffect(() => {
    if (selectedRegion) question.current?.focus()
  }, [selectedRegion])

  const submit = () => {
    const text = q.trim()
    if (!text || ask.busy) return
    if (ask.threadId) ask.start(`/api/threads/${ask.threadId}/messages`, { content: text, controls })
    else ask.start(`/api/readings/${reader.readingId}/ask`, { question: text, anchor: askAnchor, controls })
    setQ('')
  }

  return (
    <>
      <div className="mb-3 flex items-center gap-2">
        <select
          className="min-w-0 flex-1 border border-line bg-bg px-2 py-1 text-xs"
          aria-label="Conversation"
          value={ask.threadId ?? ''}
          onChange={(e) => {
            const id = e.target.value ? Number(e.target.value) : null
            ask.stop()
            ask.setThreadId(id)
            const t = threads?.find((x) => x.id === id)
            if (t?.anchor && (t.anchor.figure_id || t.anchor.sentence_ids.length)) goToAnchor(t.anchor, reader.citationDetail)
          }}
        >
          <option value="">+ New conversation</option>
          {threads?.map((t) => (
            <option key={t.id} value={t.id}>
              {t.kind === 'explain' ? 'Explain: ' : ''}
              {t.title} · {new Date(t.updated_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}
            </option>
          ))}
        </select>
      </div>
      {anchor ? (
        <div className="relative">
          <AnchorQuote anchor={anchor} label="Asking about:" />
          {!ask.threadId && (
            <button className="absolute right-0 top-0 text-xs text-muted hover:text-fg" aria-label="Ask about the whole paper instead" onClick={() => setAskAnchor(null)}>
              ✕
            </button>
          )}
        </div>
      ) : (
        <p className="mb-2 hint">Asking about: the whole paper</p>
      )}
      <div className="mt-3">
        <MessageList messages={thread?.messages ?? []} live={ask.live} anchorFallback={anchor} showUser />
      </div>
      {!ask.threadId && !ask.live && threads && threads.length > 0 && (
        <p className="mt-2 hint">Earlier conversations are in the menu above; the AI also remembers their gist.</p>
      )}
      {!ask.threadId && !ask.live && threads && threads.length === 0 && (
        <div className="mt-2 border border-dashed border-line p-3 hint">No conversations yet. Ask anything about the paper, or select text and choose Ask.</div>
      )}
      <div className="mt-3">
        <ControlsRow value={controls} defaults={defaults} onChange={setControls} compact />
        <textarea
          ref={question}
          className="input h-20"
          placeholder="Type your question…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              submit()
            }
          }}
          aria-label="Your question"
        />
        <div className="mt-2 flex items-center justify-end gap-2">
          {ask.busy && (
            <button className="hint link" onClick={ask.stop}>
              Stop
            </button>
          )}
          <button className="btn-primary btn-sm" disabled={!q.trim() || ask.busy} onClick={submit}>
            Send
          </button>
        </div>
      </div>
    </>
  )
}

// ---------------------------------------------------------------- Notes

function NotesTab() {
  const reader = useReader()
  const { data: notes } = useNotes(reader.readingId)
  const [filter, setFilter] = useState<'all' | 'key_idea' | 'question' | 'method' | 'from_ai'>('all')
  const shown = (notes ?? []).filter((note) => {
    if (filter === 'all') return true
    if (filter === 'from_ai') return note.origin === 'ai' || note.label === 'from_ai'
    return (note.label === 'from_ai' ? 'key_idea' : note.label) === filter
  })

  return (
    <>
      <div className="mb-3">
        <ChipSelect
          label="Filter notes"
          options={[{ value: 'all', label: 'All' }, ...NOTE_LABELS, { value: 'from_ai', label: 'Saved from AI' }]}
          value={filter}
          onChange={setFilter}
        />
      </div>
      {shown.length === 0 && <p className="hint">{notes?.length ? 'No notes with this label.' : 'No notes yet.'}</p>}
      <div className="space-y-3">
        {shown.map((n) => (
          <NoteCard key={n.id} note={n} />
        ))}
      </div>
      <p className="mt-4 hint">
        How to: select text → <b>Highlight</b> or <b>Note</b>. Notes also show in Review.
      </p>
    </>
  )
}

function NoteCard({ note }: { note: Note }) {
  const reader = useReader()
  const idx = useSourceIndex()
  const update = useUpdateNote(reader.readingId)
  const del = useDeleteNote(reader.readingId)
  const accept = useAcceptRefine(reader.readingId)
  const questions = useQuestionsFromNotes(reader.readingId)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(note.body)
  const [menu, setMenu] = useState(false)
  const [refining, setRefining] = useState(false)
  const [suggestion, setSuggestion] = useState<{ refined: string; changes: string[]; corrections: { claim: string; src: string[] }[] } | null>(null)
  const a = note.anchor as Anchor | null
  const where = a?.figure_id ? (idx.figures.get(a.figure_id)?.label ?? 'Figure') : a?.sentence_ids?.[0] ? idx.sentenceLabel(a.sentence_ids[0]).split(' · ')[0] : ''

  async function refine() {
    setMenu(false)
    setRefining(true)
    try {
      setSuggestion(await refineNote(note.id))
    } catch (e) {
      toast((e as Error).message)
    } finally {
      setRefining(false)
    }
  }

  return (
    <div className="border border-line px-3 py-2.5 text-sm">
      <div className="mb-1 flex items-center gap-2">
        <p className="flex-1 hint">
          {where && `${where} · `}
          {NOTE_LABEL_TEXT[note.label] ?? note.label}
          {(note.origin === 'ai' || note.label === 'from_ai') && (
            <span className="ml-1.5 inline-block rounded bg-surface px-1.5 py-0.5">Saved from AI</span>
          )}
        </p>
        <div className="relative">
          <button className="px-1 text-muted hover:text-fg" aria-label="Note actions" onClick={() => setMenu(!menu)}>
            ⋯
          </button>
          {menu && (
            <div role="menu" className="pop absolute right-0 top-full z-20 w-48 text-xs">
              <button role="menuitem" className="block w-full px-3 py-1.5 text-left hover:bg-surface" onClick={() => (setEditing(true), setMenu(false))}>
                Edit
              </button>
              {reader.aiOn && note.body.trim() && (
                <button role="menuitem" className="block w-full px-3 py-1.5 text-left hover:bg-surface" onClick={refine}>
                  ✦ Refine with AI
                </button>
              )}
              {reader.aiOn && (
                <button
                  role="menuitem"
                  className="block w-full px-3 py-1.5 text-left hover:bg-surface"
                  disabled={questions.isPending}
                  onClick={() => {
                    setMenu(false)
                    questions.mutate([note.id], { onSuccess: (r) => toast(`${r.created} review questions added`), onError: (e) => toast((e as Error).message) })
                  }}
                >
                  ✦ Make review questions
                </button>
              )}
              <div className="border-t border-line-soft px-3 py-1.5">
                <ChipSelect
                  label="Change label"
                  options={[...NOTE_LABELS]}
                  value={NOTE_LABELS.find(({ value }) => value === note.label)?.value ?? 'key_idea'}
                  onChange={(label) => (update.mutate({ id: note.id, label }), setMenu(false))}
                />
              </div>
              <button role="menuitem" className="block w-full px-3 py-1.5 text-left text-danger hover:bg-surface" onClick={() => confirm('Delete this note?') && del.mutate(note.id)}>
                Delete
              </button>
            </div>
          )}
        </div>
      </div>
      {a?.quote && <blockquote className="mb-1 border-l-2 border-line pl-2 italic text-muted">“<MathText text={a.quote} limit={160} />”</blockquote>}
      {editing ? (
        <>
          <textarea className="input h-20" value={draft} onChange={(e) => setDraft(e.target.value)} autoFocus aria-label="Edit note" />
          <div className="mt-1 flex justify-end gap-2">
            <button className="btn btn-sm" onClick={() => (setEditing(false), setDraft(note.body))}>
              Cancel
            </button>
            <button className="btn-primary btn-sm" onClick={() => update.mutate({ id: note.id, body: draft }, { onSuccess: () => setEditing(false) })}>
              Save
            </button>
          </div>
        </>
      ) : (
        note.body && <p className="whitespace-pre-wrap">{note.body}</p>
      )}
      {refining && <p className="mt-1 animate-pulse hint">✦ Refining…</p>}
      {suggestion && (
        <div className="mt-2 border border-dashed border-line p-2">
          <p className="mb-1 label">Suggested</p>
          <p className="whitespace-pre-wrap">{suggestion.refined}</p>
          {suggestion.changes.length > 0 && (
            <ul className="mt-1 list-disc pl-4 text-xs text-muted">
              {suggestion.changes.map((c) => (
                <li key={c}>{c}</li>
              ))}
            </ul>
          )}
          {suggestion.corrections.map((c) => (
            <p key={c.claim} className="mt-1 text-xs">
              ⚠ Corrected: {c.claim}{' '}
              {c.src.length > 0 && (
                <button className="link" onClick={() => showReference(c.src, reader.citationDetail)}>
                  {idx.sentenceLabel(c.src[0]).split(' · ')[0]} ↗
                </button>
              )}
            </p>
          ))}
          <div className="mt-2 flex justify-end gap-2">
            <button className="btn btn-sm" onClick={() => setSuggestion(null)}>
              Discard
            </button>
            <button className="btn-primary btn-sm" onClick={() => accept.mutate({ id: note.id, body: suggestion.refined }, { onSuccess: () => (setSuggestion(null), toast('Note updated')) })}>
              Accept
            </button>
          </div>
        </div>
      )}
      <div className="mt-1.5 flex gap-3 text-xs text-muted">
        {a && (a.figure_id || a.sentence_ids?.length) ? (
          <button className="link" onClick={() => goToAnchor(a, reader.citationDetail)}>
            Go to text
          </button>
        ) : null}
        {reader.aiOn && (
          <button className="link" onClick={() => reader.openAsk(a ?? null)}>
            Ask AI
          </button>
        )}
      </div>
    </div>
  )
}

