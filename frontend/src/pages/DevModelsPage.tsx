/** /dev/models (PLAN.md §6.2.1): which model each task uses, change it live, compare models. Dev mode only. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PageHeader } from '../components/ui/PageHeader'
import { useState } from 'react'
import { api, unwrap } from '../api/client'

export function DevModelsPage() {
  const qc = useQueryClient()
  const { data, isError } = useQuery({ queryKey: ['dev-models'], queryFn: () => unwrap(api.GET('/api/dev/models')) })
  const set = useMutation({
    mutationFn: ({ task, model }: { task: string; model: string | null }) =>
      unwrap(api.PUT('/api/dev/models/{task}', { params: { path: { task } }, body: { model } })),
    onSuccess: (d) => qc.setQueryData(['dev-models'], d),
  })
  const [tryTask, setTryTask] = useState('explain')
  const [refs, setRefs] = useState('fast, main')
  const [prompt, setPrompt] = useState('Explain in two sentences what self-attention is, for a first-year student.')
  const tryIt = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST('/api/dev/models/{task}/try', {
          params: { path: { task: tryTask } },
          body: { models: refs.split(',').map((x) => x.trim()).filter(Boolean), prompt },
        }),
      ),
  })

  if (isError) return <p className="text-danger">Dev tools are off (set PM_DEV_MODE=true on the backend).</p>
  if (!data) return <p className="hint">Loading…</p>
  const aliasOptions = Object.keys(data.aliases)

  return (
    <>
      <PageHeader title="Models (developer)" subtitle="Which model each AI task uses. Changes apply immediately and are saved on the server (not in models.yaml)." />
      <p className="mb-4 hint">
        Aliases: {Object.entries(data.aliases).map(([k, v]) => `${k} = ${v}`).join(' · ')} — AI {data.ai.enabled ? 'enabled' : `disabled (${data.ai.reason})`} ·{' '}
        <a className="link" href="/api/dev/usage/export.csv">
          Export usage CSV
        </a>
      </p>
      <div className="overflow-x-auto border border-line">
        <table className="w-full text-sm">
          <thead className="bg-surface text-left">
            <tr>
              {['Task', 'Configured model', 'Last successful model', 'From', 'Calls', 'Avg latency', 'Tokens in / out', 'Cost', 'Change'].map((h) => (
                <th key={h} className="border-b border-line px-3 py-2 font-bold">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.tasks.map((t) => (
              <tr key={t.task} className="border-b border-line-soft">
                <td className="px-3 py-1.5 font-mono text-xs">{t.task}</td>
                <td className="px-3 py-1.5">
                  {t.model}
                  {t.alias && <span className="hint"> ({t.alias})</span>}
                </td>
                <td className="px-3 py-1.5">{t.last_used_model ?? "—"}</td>
                <td className="px-3 py-1.5 hint">{t.source}</td>
                <td className="px-3 py-1.5">{t.calls}</td>
                <td className="px-3 py-1.5">{t.avg_latency_ms ? `${(t.avg_latency_ms / 1000).toFixed(1)} s` : '—'}</td>
                <td className="px-3 py-1.5">
                  {t.input_tokens.toLocaleString()} / {t.output_tokens.toLocaleString()}
                </td>
                <td className="px-3 py-1.5">{t.cost_usd != null ? `$${t.cost_usd.toFixed(3)}` : '—'}</td>
                <td className="px-3 py-1.5">
                  <select
                    className="border border-line bg-bg px-1 py-0.5 text-xs"
                    value={t.source === 'override' ? (t.alias ?? t.model) : ''}
                    onChange={(e) => set.mutate({ task: t.task, model: e.target.value || null })}
                    aria-label={`Model for ${t.task}`}
                  >
                    <option value="">models.yaml default</option>
                    {aliasOptions.map((a) => (
                      <option key={a} value={a}>
                        {a}
                      </option>
                    ))}
                    {t.source === 'override' && !t.alias && <option value={t.model}>{t.model}</option>}
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 hint">Cost is empty until prices are added to backend/config/pricing.yaml (tokens are always recorded).</p>

      <h2 className="section-title mt-8">Try a task on several models</h2>
      <div className="flex flex-wrap items-end gap-2">
        <label className="text-xs">
          Task
          <select className="input py-1" value={tryTask} onChange={(e) => setTryTask(e.target.value)}>
            {data.tasks.map((t) => (
              <option key={t.task}>{t.task}</option>
            ))}
          </select>
        </label>
        <label className="flex-1 text-xs">
          Models (aliases or provider/model, comma-separated)
          <input className="input py-1" value={refs} onChange={(e) => setRefs(e.target.value)} />
        </label>
      </div>
      <textarea className="input mt-2 h-20" value={prompt} onChange={(e) => setPrompt(e.target.value)} aria-label="Prompt" />
      <button className="btn-primary mt-2" disabled={tryIt.isPending} onClick={() => tryIt.mutate()}>
        {tryIt.isPending ? 'Running…' : 'Run'}
      </button>
      {tryIt.data && (
        <div className="mt-3 grid gap-3 md:grid-cols-3">
          {tryIt.data.map((r) => (
            <div key={r.model} className="box">
              <p className="mb-1 font-bold">
                {r.model} <span className="hint">{(r.latency_ms / 1000).toFixed(1)} s</span>
              </p>
              {r.error ? <p className="text-danger">{r.error}</p> : <p className="whitespace-pre-wrap text-sm">{r.text}</p>}
            </div>
          ))}
        </div>
      )}
    </>
  )
}
