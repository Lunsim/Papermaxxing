import { ErrorState, LoadingState } from '../components/ui/States'
import { useNavigate } from 'react-router-dom'
import type { Preferences } from '../api/client'
import { GOAL_OPTIONS, usePrefs, useSavePrefs } from '../lib/prefs'
import { ChipSelect, Field } from '../components/ui/controls'
import { ThemeToggle } from '../components/ThemeToggle'
import { useMarkOnboarded, useMe } from '../lib/auth'
import { useDraft } from '../lib/useDraft'

export function WelcomePage() {
  const navigate = useNavigate()
  const { data: me } = useMe()
  const { data, isError, error, refetch } = usePrefs()
  const { value: prefs, update, dirty } = useDraft<Preferences>(data?.data)
  const savePrefs = useSavePrefs()
  const markOnboarded = useMarkOnboarded()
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
        <section className="box max-w-2xl">
          <h1 className="page-title">Welcome{me?.display_name ? `, ${me.display_name}` : ''}</h1>
          <p className="mb-5 text-muted">Set a default reading goal, or choose one when you add a paper.</p>
          {isError ? <ErrorState title="Couldn't load your preferences" error={error} onRetry={() => refetch()} /> : prefs ? (
            <Field title="What do you usually want from a paper?">
              <ChipSelect
                label="Default goal"
                options={GOAL_OPTIONS.map((goal) => ({ value: goal.value, label: goal.short }))}
                value={prefs.goals.default_goal}
                onChange={(value) => update((draft) => void (draft.goals.default_goal = value))}
              />
            </Field>
          ) : <LoadingState />}
          <div className="mt-5 flex justify-end gap-2">
            <button className="btn" onClick={() => finish(false)} disabled={busy}>Skip setup</button>
            <button className="btn-primary" onClick={() => finish(true)} disabled={busy || !prefs}>Go to library</button>
          </div>
        </section>
      </main>
    </div>
  )
}
