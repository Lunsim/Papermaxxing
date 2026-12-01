import { useNavigate } from 'react-router-dom'
import { PageHeader } from '../components/ui/PageHeader'
import { ErrorState, LoadingState } from '../components/ui/States'
import type { Preferences } from '../api/client'
import { PreviewPanel } from '../components/prefs/PreviewPanel'
import {
  AboutYouSection,
  AfterReadingSection,
  AiHelpSection,
  DisplaySection,
  GoalsSection,
  MemorySection,
  PresentationSection,
} from '../components/prefs/sections'
import { summaries } from '../components/prefs/summaries'
import { Collapsible } from '../components/ui/controls'
import { toast } from '../lib/toast'
import { usePrefs, useSavePrefs } from '../lib/prefs'
import { useDraft } from '../lib/useDraft'

/** My preferences (PLAN.md §5.2): collapsible sections, "what this changes", live preview. */
export function PreferencesPage() {
  const { data, isPending, isError, error, refetch } = usePrefs()
  const { value: prefs, update, dirty, reset } = useDraft<Preferences>(data?.data)
  const save = useSavePrefs()
  const navigate = useNavigate()

  if (isError) return <ErrorState title="Couldn't load your preferences" error={error} onRetry={() => refetch()} />
  if (isPending || !prefs) return <LoadingState label="Loading your preferences…" />

  const onSave = () =>
    save.mutate(prefs, {
      onSuccess: () => toast('Saved. Applies to new papers and future AI answers.'),
    })

  return (
    <>
      <PageHeader title="My preferences" subtitle="Your defaults for every paper — you can change them for one paper when you add it. Open a section to see what each setting does." />

      <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
        <div className="min-w-0 flex-1">
          <Collapsible title="About you" summary={summaries.about(prefs)} defaultOpen>
            <AboutYouSection prefs={prefs} update={update} />
          </Collapsible>
          <Collapsible title="Your goals" summary={summaries.goals(prefs)}>
            <GoalsSection prefs={prefs} update={update} />
          </Collapsible>
          <Collapsible title="How the paper is presented" summary={summaries.presentation(prefs)} defaultOpen>
            <PresentationSection prefs={prefs} update={update} />
          </Collapsible>
          <Collapsible title="How AI helps" summary={summaries.ai(prefs)}>
            <AiHelpSection prefs={prefs} update={update} />
          </Collapsible>
          <Collapsible title="After reading" summary={summaries.after(prefs)}>
            <AfterReadingSection prefs={prefs} update={update} />
          </Collapsible>
          <Collapsible title="Display" summary={summaries.display(prefs)}>
            <DisplaySection prefs={prefs} update={update} />
          </Collapsible>
          <Collapsible title="What Papermaxxing remembers about you" summary="View or edit">
            <MemorySection />
          </Collapsible>

          <div className="sticky bottom-0 -mx-1 mt-4 flex items-center justify-end gap-2 bg-bg px-1 py-3">
            {dirty && <span className="mr-auto hint">You have unsaved changes.</span>}
            {dirty && (
              <button className="btn" onClick={reset}>
                Discard
              </button>
            )}
            {!dirty && (
              <button className="btn" onClick={() => navigate('/')}>
                Back to library
              </button>
            )}
            <button className="btn-primary" disabled={!dirty || save.isPending} onClick={onSave}>
              {save.isPending ? 'Saving…' : 'Save'}
            </button>
          </div>
        </div>

        <aside className="w-full lg:sticky lg:top-6 lg:w-[360px]">
          <PreviewPanel prefs={prefs} />
        </aside>
      </div>
    </>
  )
}
