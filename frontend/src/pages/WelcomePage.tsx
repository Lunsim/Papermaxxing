import { useState } from 'react'
import { ErrorState, LoadingState } from '../components/ui/States'
import { useNavigate } from 'react-router-dom'
import type { Preferences } from '../api/client'
import { PreviewPanel } from '../components/prefs/PreviewPanel'
import { AboutYouSection, AiHelpSection, GoalsSection, PresentationSection, type Update } from '../components/prefs/sections'
import { ThemeToggle } from '../components/ThemeToggle'
import { useMarkOnboarded, useMe } from '../lib/auth'
import { usePrefs, useSavePrefs } from '../lib/prefs'
import { useDraft } from '../lib/useDraft'

/** First-run onboarding (PLAN.md §5.0 / §5.2): the preference sections one step at a time, each skippable. */
const STEPS: { title: string; why: string; preview?: boolean; Body: (p: { prefs: Preferences; update: Update }) => React.ReactNode }[] = [
  { title: 'About you', why: 'Helps the AI pitch explanations at the right level: less for topics you know, more for new ones.', Body: AboutYouSection },
  { title: 'Your goals', why: 'Shapes your reading plans and what explanations focus on.', Body: GoalsSection },
  { title: 'How the paper is presented', why: 'See the difference in the preview on the right.', preview: true, Body: PresentationSection },
  { title: 'How AI helps', why: 'Defaults for Explain and Ask. You can still change length and depth on any single answer.', preview: true, Body: AiHelpSection },
]

export function WelcomePage() {
  const [step, setStep] = useState(0)
  const navigate = useNavigate()
  const { data: me } = useMe()
  const { data, isError, error, refetch } = usePrefs()
  const { value: prefs, update, dirty } = useDraft<Preferences>(data?.data)
  const savePrefs = useSavePrefs()
  const markOnboarded = useMarkOnboarded()
  const s = STEPS[step]
  const last = step === STEPS.length - 1
  const busy = savePrefs.isPending || markOnboarded.isPending

  const finish = async (keepChanges: boolean) => {
    if (keepChanges && dirty && prefs) await savePrefs.mutateAsync(prefs)
    markOnboarded.mutate(undefined, { onSuccess: () => navigate('/', { replace: true }) })
  }

  return (
    <div className="min-h-screen">
      <header className="flex h-14 items-center border-b-2 border-line px-8">
        <span className="mr-auto text-lg font-bold">Papermaxxing</span>
        <ThemeToggle />
      </header>

      <main className="mx-auto max-w-5xl px-6 py-8">
        <p className="hint">Welcome{me ? `, ${me.display_name || me.username}` : ''}! A few quick questions to set your defaults.</p>
        <ol className="my-5 flex gap-2" aria-label="Setup progress">
          {STEPS.map((st, i) => (
            <li key={st.title} className="flex-1">
              <button
                onClick={() => setStep(i)}
                aria-current={i === step ? 'step' : undefined}
                className={`h-1.5 w-full ${i <= step ? 'bg-inverse-bg' : 'bg-line-soft'}`}
                aria-label={st.title}
              />
              <span className={`mt-1 block text-xs ${i === step ? 'font-bold' : 'text-muted'}`}>{st.title}</span>
            </li>
          ))}
        </ol>

        <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
          <section className="box min-w-0 flex-1">
            <p className="hint">
              Step {step + 1} of {STEPS.length}
            </p>
            <h1 className="page-title">{s.title}</h1>
            <p className="mb-5 text-muted">{s.why}</p>
            {isError ? <ErrorState title="Couldn't load your preferences" error={error} onRetry={() => refetch()} /> : prefs ? <s.Body prefs={prefs} update={update} /> : <LoadingState />}
          </section>
          {s.preview && prefs && (
            <aside className="w-full lg:w-[360px]">
              <PreviewPanel prefs={prefs} />
            </aside>
          )}
        </div>

        <div className="mt-6 flex items-center gap-2">
          <button className="btn" onClick={() => setStep(step - 1)} disabled={step === 0 || busy}>
            ← Back
          </button>
          <button className="ml-auto link hint" onClick={() => finish(true)} disabled={busy}>
            Skip setup
          </button>
          <button className="btn" onClick={() => (last ? finish(true) : setStep(step + 1))} disabled={busy}>
            Skip for now
          </button>
          <button className="btn-primary" onClick={() => (last ? finish(true) : setStep(step + 1))} disabled={busy}>
            {last ? 'Finish' : 'Next →'}
          </button>
        </div>
        <p className="mt-3 text-right hint">You can change all of this later in My preferences.</p>
      </main>
    </div>
  )
}
