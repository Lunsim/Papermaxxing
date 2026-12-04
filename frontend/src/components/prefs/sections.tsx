/**
 * Preference section bodies (PLAN.md §5.2). Used by the Preferences page (as collapsible
 * cards) and by the onboarding wizard (one per step). Every setting says what it changes.
 */
import { useState } from 'react'
import type { Preferences } from '../../api/client'
import {
  EXPLAIN_OPTIONS,
  GOAL_OPTIONS,
  LENGTH_OPTIONS,
  LEVEL_OPTIONS,
  PRESENTATION_OPTIONS,
  ROLE_OPTIONS,
  useMemoryDoc,
  useSaveMemory,
} from '../../lib/prefs'
import { setTheme } from '../../lib/theme'
import { Checkbox, ChipMulti, ChipSelect, Field, RadioList, Segmented } from '../ui/controls'
import { TopicPicker } from './TopicPicker'

export type Update = (fn: (p: Preferences) => void) => void

type Props = { prefs: Preferences; update: Update }

export function AboutYouSection({ prefs, update }: Props) {
  const a = prefs.about
  return (
    <>
      <div className="mb-5 flex flex-col gap-5 md:flex-row">
        <div className="flex-1">
          <Field title="I am a…" effect="Sets the overall level of explanations.">
            <ChipSelect label="I am a" options={[...ROLE_OPTIONS]} value={a.role} onChange={(v) => update((p) => void (p.about.role = v))} />
          </Field>
        </div>
        <div className="flex-1">
          <Field title="My field" effect="Explanations use examples from your field.">
            <input
              className="input"
              placeholder="e.g. Computer Science, Psychology"
              value={a.field}
              onChange={(e) => update((p) => void (p.about.field = e.target.value))}
            />
          </Field>
        </div>
      </div>
      <Field title="What do you already know?" effect="AI explains less for topics you know and more for new ones. Hard-word marks skip topics you're expert in.">
        {a.known_topics.length > 0 && (
          <ul className="mb-2 border border-line">
            {a.known_topics.map((t, i) => (
              <li key={t.topic} className="flex items-center gap-3 border-b border-line px-3 py-2 last:border-b-0">
                <span className="flex-1">{t.topic}</span>
                <Segmented
                  label={`${t.topic} level`}
                  options={[...LEVEL_OPTIONS]}
                  value={t.level}
                  onChange={(v) => update((p) => void (p.about.known_topics[i].level = v))}
                />
                <button
                  type="button"
                  className="px-1 text-muted hover:text-fg"
                  aria-label={`Remove ${t.topic}`}
                  onClick={() => update((p) => void p.about.known_topics.splice(i, 1))}
                >
                  ✕
                </button>
              </li>
            ))}
          </ul>
        )}
        <TopicPicker
          exclude={a.known_topics.map((t) => t.topic)}
          placeholder="+ Add a topic you know (e.g. Transformers, Statistics)"
          onPick={(topic) => update((p) => void p.about.known_topics.push({ topic, level: 'some' }))}
        />
      </Field>
    </>
  )
}

export function GoalsSection({ prefs, update }: Props) {
  const g = prefs.goals
  return (
    <>
      <Field title="What do you want to learn?" effect="We use these to focus explanations and point out relevant parts of papers.">
        <div className="mb-2 flex flex-wrap gap-1.5">
          {g.learn_topics.map((t, i) => (
            <span key={t} className="chip-on gap-2">
              {t}
              <button type="button" aria-label={`Remove ${t}`} onClick={() => update((p) => void p.goals.learn_topics.splice(i, 1))}>
                ✕
              </button>
            </span>
          ))}
        </div>
        <TopicPicker exclude={g.learn_topics} placeholder="+ Add a topic or skill" onPick={(t) => update((p) => void p.goals.learn_topics.push(t))} />
      </Field>
      <Field title="When you read a paper, what do you mostly want?" effect="Your default goal for new papers. It shapes the reading plan; you can change it per paper.">
        <RadioList
          label="Default goal"
          options={GOAL_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
          value={g.default_goal}
          onChange={(v) => update((p) => void (p.goals.default_goal = v))}
        />
      </Field>
      <Field title="How do you like to read?" effect="Changes how plans are ordered and how much they skip.">
        <RadioList
          label="Reading style"
          options={[
            { value: 'start_to_finish', label: 'Read start to finish' },
            { value: 'skim_then_key_parts', label: 'Skim first, then read the key parts' },
            { value: 'jump_to_parts', label: 'Jump straight to the parts I need' },
          ]}
          value={g.reading_style}
          onChange={(v) => update((p) => void (p.goals.reading_style = v))}
        />
      </Field>
    </>
  )
}

export function PresentationSection({ prefs, update }: Props) {
  return (
    <>
      <Field
        title="How would you like the paper presented?"
        effect="Applies to papers you open from now on. Papers you've already started keep their current version (you can re-render them from Paper settings)."
      >
        <RadioList
          label="Presentation"
          options={PRESENTATION_OPTIONS.map((o) => ({ ...o }))}
          value={prefs.presentation.mode}
          onChange={(v) => update((p) => void (p.presentation.mode = v))}
        />
      </Field>
      <Field title="Hard words" effect="Underlines technical terms you may not know; click one for a quick definition.">
        <Checkbox checked={prefs.presentation.mark_hard_words} onChange={(v) => update((p) => void (p.presentation.mark_hard_words = v))}>
          Mark hard words so I can click them
        </Checkbox>
      </Field>
    </>
  )
}

export function AiHelpSection({ prefs, update }: Props) {
  const ai = prefs.ai
  const [showOther, setShowOther] = useState(!!ai.explain_with_custom)
  return (
    <>
      <Field title="When should AI help?" effect="Controls whether the AI panel and hard-word marks appear while you read.">
        <RadioList
          label="When should AI help"
          options={[
            {
              value: 'on_request',
              label: 'Only when I ask',
              help: 'AI stays available, but only responds after you click Explain, Ask AI, or select text.',
            },
            { value: 'mark_words', label: 'Mark hard words so I can click them' },
            { value: 'never', label: "Never (I'll read on my own)" },
          ]}
          value={ai.mode}
          onChange={(v) => update((p) => void (p.ai.mode = v))}
        />
      </Field>
      <div className="mb-5 flex flex-col gap-5 md:flex-row">
        <div className="flex-1">
          <Field title="Answer length" effect="Default length of Explain and Ask answers. You can change it on any answer.">
            <Segmented label="Answer length" options={[...LENGTH_OPTIONS]} value={ai.answer_length} onChange={(v) => update((p) => void (p.ai.answer_length = v))} />
          </Field>
        </div>
        <div className="flex-1">
          <Field title="Technical depth" effect="How technical answers are by default.">
            <Segmented
              label="Technical depth"
              options={[
                { value: 'intuitive', label: 'Intuitive' },
                { value: 'standard', label: 'Standard' },
                { value: 'technical', label: 'Technical' },
              ]}
              value={ai.technical_depth}
              onChange={(v) => update((p) => void (p.ai.technical_depth = v))}
            />
          </Field>
        </div>
      </div>
      <Field title="Explain with…" effect="The kind of explanation you prefer. Pick one or more.">
        <div className="flex flex-wrap items-center gap-1.5">
          <ChipMulti label="Explain with" options={[...EXPLAIN_OPTIONS]} value={ai.explain_with} onChange={(v) => update((p) => void (p.ai.explain_with = v))} />
          <button type="button" className={showOther ? 'chip-on' : 'chip text-muted'} onClick={() => {
            if (showOther) update((p) => void (p.ai.explain_with_custom = ''))
            setShowOther(!showOther)
          }}>
            Other…
          </button>
        </div>
        {showOther && (
          <input
            className="input mt-2 max-w-md"
            placeholder="e.g. analogies to cooking, step-by-step"
            value={ai.explain_with_custom}
            onChange={(e) => update((p) => void (p.ai.explain_with_custom = e.target.value))}
            autoFocus
          />
        )}
      </Field>
      <Field title="Outside sources" effect="Lets answers cite reputable sources beyond the paper (always labeled separately from the paper).">
        <Checkbox checked={ai.cite_external} onChange={(v) => update((p) => void (p.ai.cite_external = v))}>
          Allow external sources in answers
        </Checkbox>
      </Field>
      <Field title="References in answers" effect="AI answers point to the part of the paper they're based on. Clicking a reference highlights this much of the paper.">
        <Segmented
          label="Reference highlight"
          options={[
            { value: 'paragraph', label: 'Whole paragraph' },
            { value: 'sentence', label: 'Exact sentence' },
          ]}
          value={ai.citation_detail}
          onChange={(v) => update((p) => void (p.ai.citation_detail = v))}
        />
      </Field>
      <p className="hint">AI answers always show which part of the paper they come from.</p>
    </>
  )
}

export function AfterReadingSection({ prefs, update }: Props) {
  return (
    <Field title="After reading" effect="What the Review page offers when you finish a paper.">
      <div className="space-y-1.5">
        <Checkbox
          checked={prefs.after_reading.quiz}
          onChange={(v) => update((p) => void (p.after_reading.quiz = v))}
          help="When on, finishing a paper prompts you to check what stuck with a short quiz. When off, no quiz is suggested after you finish."
        >
          Give me a short quiz
        </Checkbox>
        <Checkbox
          checked={prefs.after_reading.reminders}
          onChange={(v) => update((p) => void (p.after_reading.reminders = v))}
          help="When on, you can be prompted to revisit the paper later. When off, no review reminder is suggested or scheduled."
        >
          Remind me to review later
        </Checkbox>
      </div>
    </Field>
  )
}

export function DisplaySection({ prefs, update }: Props) {
  const d = prefs.display
  return (
    <>
      <Field title="Theme" effect="Day or night mode. “System” follows your computer's setting.">
        <Segmented
          label="Theme"
          options={[
            { value: 'light', label: '☀ Light' },
            { value: 'dark', label: '☾ Dark' },
            { value: 'system', label: '◐ System' },
          ]}
          value={d.theme}
          onChange={(v) => {
            setTheme(v)
            update((p) => void (p.display.theme = v))
          }}
        />
      </Field>
      <Field title="Progress bar" effect="Choose what the progress bar measures, or hide it. The bar is always labeled with what it measures.">
        <Checkbox checked={d.show_progress} onChange={(v) => update((p) => void (p.display.show_progress = v))}>
          Show progress bars
        </Checkbox>
        {d.show_progress && (
          <div className="mt-2">
            <Segmented
              label="Progress measures"
              options={[
                { value: 'paper', label: 'Whole paper' },
                { value: 'goal', label: 'My reading goal' },
              ]}
              value={d.progress_measure}
              onChange={(v) => update((p) => void (p.display.progress_measure = v))}
            />
          </div>
        )}
      </Field>
    </>
  )
}

/** "What Papermaxxing remembers about you": the editable user memory file (PLAN.md §6.4). */
export function MemorySection() {
  const { data } = useMemoryDoc()
  if (!data) return <p className="hint">Loading…</p>
  return <MemoryEditor key={data.text} initial={data.text} />
}

function MemoryEditor({ initial }: { initial: string }) {
  const save = useSaveMemory()
  const [text, setText] = useState(initial)
  return (
    <>
      <p className="mb-2 hint">
        The AI keeps short notes about what you know and how you like explanations, so it can help better over time. You can edit or delete
        anything here. Your settings above always take priority over these notes.
      </p>
      <textarea className="input h-48 font-mono text-xs" value={text} onChange={(e) => setText(e.target.value)} aria-label="Memory notes" />
      <div className="mt-2 flex gap-2">
        <button type="button" className="btn btn-sm" disabled={text === initial || save.isPending} onClick={() => save.mutate(text)}>
          Save notes
        </button>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => {
            if (confirm('Clear everything Papermaxxing remembers about you?')) save.mutate('## Knows\n\n## Struggles with\n\n## Interests\n\n## Explanation style\n')
          }}
        >
          Forget everything
        </button>
      </div>
    </>
  )
}
