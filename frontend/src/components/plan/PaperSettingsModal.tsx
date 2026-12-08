/**
 * "Settings for this paper" (Figma reader modal, PLAN.md §5.5 / §6.7).
 * Plan-affecting changes recompute the plan (asking first if the user edited it).
 * Render-affecting changes will re-render the paper once AI rendering exists (M3).
 */
import { useState } from 'react'
import type { Reading } from '../../api/client'
import { usePrefs } from '../../lib/prefs'
import { type PlanOut, type ReadingSettings, planInputs, useSavePlan, useUpdateSettings } from '../../lib/reading'
import { useReadingMemory, useSaveReadingMemory } from '../../lib/progress'
import { toast } from '../../lib/toast'
import { Modal } from '../ui/Modal'
import { Collapsible } from '../ui/controls'
import { PaperSettingsForm } from './PaperSettingsForm'
import { PlanEditor } from './PlanEditor'

export function PaperSettingsModal({ reading, plan, onClose }: { reading: Reading; plan: PlanOut | null; onClose: () => void }) {
  const { data: prefs } = usePrefs()
  const [settings, setSettings] = useState<ReadingSettings>(reading.settings)
  const [planDraft, setPlanDraft] = useState<PlanOut | null>(plan)
  const [tab, setTab] = useState<'settings' | 'plan'>('settings')
  const update = useUpdateSettings(reading.id)
  const savePlan = useSavePlan(reading.id)

  const planChanged = JSON.stringify(planInputs(settings)) !== JSON.stringify(planInputs(reading.settings))
  const settingsChanged = JSON.stringify(settings) !== JSON.stringify(reading.settings)
  const planEdited = !!planDraft && JSON.stringify(planDraft) !== JSON.stringify(plan)

  async function save() {
    if (settingsChanged) {
      let keep = false
      if (planChanged && (plan?.edited_by_user || planEdited)) {
        keep = !confirm('You edited this paper’s reading plan. Replace it with a new plan for your updated settings?\n\nOK = new plan · Cancel = keep my edited plan')
      }
      const res = await update.mutateAsync({ settings, keep_edited_plan: keep })
      const parts = ['Settings saved']
      if (res.plan) parts.push('reading plan updated')
      if (res.render_version_id) parts.push('re-rendering with your new settings (previous version kept)')
      if (planEdited && planDraft && (!planChanged || keep)) {
        await savePlan.mutateAsync(planDraft)
        parts.push('reading plan saved')
      }
      toast(parts.join(' · '))
    } else if (planEdited && planDraft) {
      await savePlan.mutateAsync(planDraft)
      toast('Reading plan saved')
    }
    onClose()
  }

  const busy = update.isPending || savePlan.isPending
  return (
    <Modal title="Settings for this paper" onClose={onClose} width="max-w-2xl">
      <div className="mb-4 inline-flex border border-line">
        {(['settings', 'plan'] as const).map((t) => (
          <button key={t} onClick={() => setTab(t)} className={`border-r border-line px-4 py-1.5 last:border-r-0 ${tab === t ? 'bg-inverse-bg text-inverse-fg' : 'hover:bg-surface'}`}>
            {t === 'settings' ? 'Settings' : 'Reading plan'}
          </button>
        ))}
      </div>

      {tab === 'settings' ? (
        <>
          <PaperSettingsForm
            paperId={reading.paper.id} settings={settings} onChange={setSettings} prefs={prefs?.data} compact
            advancedContent={<Collapsible title="Reading memory"><ReadingMemoryEditor readingId={reading.id} /></Collapsible>}
          />
          {planChanged && <p className="mt-3 hint">Saving will update your reading plan for these answers.</p>}
        </>
      ) : planDraft ? (
        <PlanEditor
          plan={planDraft}
          budget={settings.time_budget}
          onChange={(p) => setPlanDraft({ ...planDraft, ...p })}
          edited={planEdited}
          onRegenerate={planEdited ? () => setPlanDraft(plan) : undefined}
        />
      ) : (
        <p className="hint">No plan yet — save your settings to make one.</p>
      )}

      {update.isError && <p className="mt-3 text-danger">{(update.error as Error).message}</p>}
      <div className="mt-5 flex justify-end gap-2">
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button className="btn-primary" onClick={save} disabled={busy || (!settingsChanged && !planEdited)}>
          {busy ? 'Saving…' : 'Save'}
        </button>
      </div>
    </Modal>
  )
}

/** What the AI remembers about this reading (editable; updated in the background every few interactions). */
function ReadingMemoryEditor({ readingId }: { readingId: number }) {
  const { data } = useReadingMemory(readingId)
  if (!data) return <p className="hint">Loading…</p>
  return <MemoryText key={data.text} readingId={readingId} initial={data.text} />
}

function MemoryText({ readingId, initial }: { readingId: number; initial: string }) {
  const save = useSaveReadingMemory(readingId)
  const [text, setText] = useState(initial)
  return (
    <>
      <p className="mb-2 hint">
        Short notes the AI keeps about this reading (what you've understood, open questions), so answers can build on them. It updates them every few
        interactions. Edit or delete anything. What it knows about you in general is in{' '}
        <a className="link" href="/preferences">
          My preferences
        </a>
        .
      </p>
      <textarea className="input h-44 font-mono text-xs" value={text} onChange={(e) => setText(e.target.value)} aria-label="Reading memory" />
      <div className="mt-2 flex justify-end">
        <button className="btn btn-sm" disabled={text === initial || save.isPending} onClick={() => save.mutate(text, { onSuccess: () => toast('Memory saved') })}>
          Save memory
        </button>
      </div>
    </>
  )
}
