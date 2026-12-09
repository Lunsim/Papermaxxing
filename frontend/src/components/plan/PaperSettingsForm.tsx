/** "2. For this paper" (Figma Add-paper step 2 and the reader's Paper settings modal). */
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { Preferences } from '../../api/client'
import {
  CITATION_DETAIL_OPTIONS,
  EXPLAIN_OPTIONS,
  GOAL_OPTIONS,
  LENGTH_OPTIONS,
  LEVEL_OPTIONS,
  PRESENTATION_OPTIONS,
  TIME_OPTIONS,
  labelOf,
} from '../../lib/prefs'
import type { ReadingSettings } from '../../lib/reading'
import { Checkbox, ChipMulti, ChipSelect, Collapsible, Field, RadioList, Segmented } from '../ui/controls'
import { AskMeDialog } from './AskMeDialog'

type Props = {
  paperId: number
  settings: ReadingSettings
  onChange: (s: ReadingSettings) => void
  prefs: Preferences | undefined
  compact?: boolean // modal layout
  advancedContent?: ReactNode
}

export function PaperSettingsForm({ paperId, settings: s, onChange, prefs, compact, advancedContent }: Props) {
  const [askMe, setAskMe] = useState(false)
  const set = (patch: Partial<ReadingSettings>) => onChange({ ...s, ...patch })
  const setOverride = (patch: Partial<ReadingSettings['overrides']>) => onChange({ ...s, overrides: { ...s.overrides, ...patch } })
  const o = s.overrides
  const eff = {
    presentation: o.presentation ?? prefs?.presentation.mode ?? 'original',
    hard: o.mark_hard_words ?? prefs?.presentation.mark_hard_words ?? true,
    length: o.answer_length ?? prefs?.ai.answer_length ?? 'short',
    explain: o.explain_with ?? prefs?.ai.explain_with ?? ['plain'],
    custom: o.explain_with_custom ?? prefs?.ai.explain_with_custom ?? '',
  }
  const defaultsLine = prefs
    ? [
        labelOf(PRESENTATION_OPTIONS, prefs.presentation.mode),
        `${labelOf(LENGTH_OPTIONS, prefs.ai.answer_length)} answers`,
        prefs.ai.explain_with.map((x) => labelOf(EXPLAIN_OPTIONS, x)).join(', '),
        prefs.presentation.mark_hard_words ? 'Mark hard words' : null,
      ]
        .filter(Boolean)
        .join(' · ')
    : ''

  return (
    <>
      <Field title="What do you want from this paper?" effect={compact ? undefined : 'Set from your preferences. Change it for this paper only. It shapes your reading plan.'}>
        <ChipSelect
          label="Goal for this paper"
          options={[...GOAL_OPTIONS.map((g) => ({ value: g.value, label: g.short })), { value: 'custom', label: 'Custom…' }]}
          value={s.goal}
          onChange={(goal) => set({ goal })}
        />
        {s.goal === 'custom' && (
          <input
            className="input mt-2"
            autoFocus
            placeholder="Describe your goal, e.g. “Understand how they evaluate robustness”"
            value={s.goal_custom}
            onChange={(e) => set({ goal_custom: e.target.value })}
          />
        )}
      </Field>

      <Field title="Anything you want to find out? (optional)" effect={compact ? undefined : 'We’ll flag it if this paper may not answer it.'}>
        <input className="input" placeholder="e.g. How is this different from RNNs?" value={s.find_out} onChange={(e) => set({ find_out: e.target.value })} />
      </Field>

      <Collapsible title="Advanced options" summary="Familiarity, time, presentation, and references">
        <Field title="How well do you know this topic?" effect={compact ? undefined : 'More background is explained when you’re new. Not sure? Let a 3-question check decide.'}>
          <div className="flex flex-wrap items-center gap-3">
            <Segmented label="Familiarity" options={[...LEVEL_OPTIONS]} value={s.familiarity} onChange={(familiarity) => set({ familiarity })} />
            <button type="button" className="btn" onClick={() => setAskMe(true)}>
              ✦ Ask Me
            </button>
          </div>
        </Field>

        <Field title="How much time do you have?" effect={compact ? undefined : 'The plan fits what to read, skim or skip into this time.'}>
          <Segmented label="Time" options={TIME_OPTIONS} value={s.time_budget} onChange={(time_budget) => set({ time_budget })} />
        </Field>

        <Field title="References in answers" effect="Choose how much text a paper citation highlights.">
          <RadioList
            label="Reference highlight for this paper"
            options={[
              { value: 'default', label: `Use my default (${labelOf(CITATION_DETAIL_OPTIONS, prefs?.ai.citation_detail ?? 'paragraph')})` },
              ...CITATION_DETAIL_OPTIONS,
            ]}
            value={s.citation_detail ?? 'default'}
            onChange={(detail) => set({ citation_detail: detail === 'default' ? null : detail })}
          />
        </Field>

        <div className={compact ? '' : 'box'}>
          <div className="flex items-center gap-3">
            <b className="flex-1">AI settings for this paper</b>
            <Checkbox checked={s.use_my_preferences} onChange={(v) => set({ use_my_preferences: v })}>
              Use my preferences
            </Checkbox>
          </div>
          {s.use_my_preferences ? (
            <p className="mt-1 hint">
              {defaultsLine} —{' '}
              <Link to="/preferences" className="link">
                edit defaults
              </Link>
            </p>
          ) : (
            <div className="mt-4 border-t border-line-soft pt-4">
              <Field title="Presentation" effect="How this paper is shown.">
                <RadioList
                  label="Presentation for this paper"
                  options={PRESENTATION_OPTIONS.map((p) => ({ value: p.value, label: p.label }))}
                  value={eff.presentation}
                  onChange={(presentation) => setOverride({ presentation })}
                />
              </Field>
              <Field title="Hard words">
                <Checkbox checked={eff.hard} onChange={(mark_hard_words) => setOverride({ mark_hard_words })}>
                  Mark hard words so I can click them
                </Checkbox>
              </Field>
              <Field title="Answer length">
                <Segmented label="Answer length for this paper" options={[...LENGTH_OPTIONS]} value={eff.length} onChange={(answer_length) => setOverride({ answer_length })} />
              </Field>
              <Field title="Explain with…">
                <ChipMulti label="Explain with for this paper" options={[...EXPLAIN_OPTIONS]} value={eff.explain} onChange={(explain_with) => setOverride({ explain_with })} />
                <label className="mt-2 block">
                  <span className="hint">Custom explanation instructions (optional)</span>
                  <input
                    className="input mt-1"
                    placeholder="e.g. Explain equations step by step"
                    value={eff.custom}
                    onChange={(e) => setOverride({ explain_with_custom: e.target.value })}
                  />
                </label>
                {o.explain_with_custom != null && (
                  <button type="button" className="mt-1 hint link" onClick={() => setOverride({ explain_with_custom: null })}>
                    Use default instructions
                  </button>
                )}
              </Field>
            </div>
          )}
        </div>

        {advancedContent}
      </Collapsible>

      {askMe && (
        <AskMeDialog
          paperId={paperId}
          onClose={() => setAskMe(false)}
          onPick={(familiarity) => {
            set({ familiarity })
            setAskMe(false)
          }}
        />
      )}
    </>
  )
}
