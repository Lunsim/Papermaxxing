import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, unwrap, type Reading } from '../api/client'
import type { components } from '../api/schema'
import { keys } from './papers'
import { progressKey } from './progress'

type S = components['schemas']
export type ReadingSettings = S['ReadingSettings-Output']
export type Plan = S['Plan-Output']
export type PlanOut = S['PlanOut']
export type PlanItem = S['PlanItem-Output']
export type ProbeQuestion = S['ProbeQuestion']

export function useDebounced<T>(value: T, ms = 600): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return v
}

export function useReadingDefaults(paperId: number | null, enabled = true) {
  return useQuery({
    queryKey: ['reading-defaults', paperId],
    enabled: paperId != null && enabled,
    staleTime: Infinity,
    queryFn: () => unwrap(api.GET('/api/papers/{paper_id}/reading-defaults', { params: { path: { paper_id: paperId! } } })),
  })
}

/** Plan inputs only (presentation/AI overrides don't change the plan). */
export function planInputs(s: ReadingSettings) {
  return { goal: s.goal, goal_custom: s.goal_custom.trim(), familiarity: s.familiarity, time_budget: s.time_budget, find_out: s.find_out.trim() }
}

export function usePlanPreview(paperId: number | null, settings: ReadingSettings | undefined, enabled = true) {
  const inputs = useDebounced(settings ? planInputs(settings) : null, 700)
  return useQuery({
    queryKey: ['plan-preview', paperId, inputs],
    enabled: paperId != null && !!inputs && !!settings && enabled,
    staleTime: Infinity,
    placeholderData: keepPreviousData,
    queryFn: () =>
      unwrap(api.POST('/api/papers/{paper_id}/plan-preview', { params: { path: { paper_id: paperId! } }, body: { settings: settings! } })),
  })
}

export function useFamiliarityCheck(paperId: number, enabled: boolean) {
  return useQuery({
    queryKey: ['familiarity-check', paperId],
    enabled,
    staleTime: Infinity,
    retry: false,
    queryFn: () => unwrap(api.GET('/api/papers/{paper_id}/familiarity-check', { params: { path: { paper_id: paperId } } })),
  })
}

export function scoreFamiliarity(paperId: number, correct: number, total: number) {
  return unwrap(api.POST('/api/papers/{paper_id}/familiarity-check/score', { params: { path: { paper_id: paperId } }, body: { correct, total } }))
}

export function useStartReading() {
  const qc = useQueryClient()
  return useMutation({
    meta: { inlineError: true },
    mutationFn: (body: { paper_id: number; settings: ReadingSettings; plan: Plan | null }) => unwrap(api.POST('/api/readings', { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.readings }),
  })
}

export function usePlan(readingId: number) {
  return useQuery({
    queryKey: ['plan', readingId],
    queryFn: () => unwrap(api.GET('/api/readings/{reading_id}/plan', { params: { path: { reading_id: readingId } } })),
  })
}

export function useSavePlan(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (plan: Plan) => unwrap(api.PUT('/api/readings/{reading_id}/plan', { params: { path: { reading_id: readingId } }, body: plan })),
    onSuccess: (p) => {
      qc.setQueryData(['plan', readingId], p)
      qc.invalidateQueries({ queryKey: progressKey(readingId) })
      qc.invalidateQueries({ queryKey: keys.readings })
      qc.invalidateQueries({ queryKey: ['render', readingId] }) // skipped sections may have changed
    },
  })
}

export function useUpdateSettings(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    meta: { inlineError: true },
    mutationFn: (body: { settings: ReadingSettings; keep_edited_plan?: boolean }) =>
      unwrap(api.PATCH('/api/readings/{reading_id}/settings', { params: { path: { reading_id: readingId } }, body: { settings: body.settings, keep_edited_plan: body.keep_edited_plan ?? false, replan: true } })),
    onSuccess: (res) => {
      if (res.plan) {
        qc.setQueryData(['plan', readingId], res.plan)
        qc.invalidateQueries({ queryKey: progressKey(readingId) })
      }
      qc.setQueryData<Reading>(keys.reading(readingId), (reading) => reading && { ...reading, settings: res.settings })
      qc.invalidateQueries({ queryKey: keys.reading(readingId) })
      qc.invalidateQueries({ queryKey: keys.readings })
      qc.invalidateQueries({ queryKey: ['render', readingId] })
    },
  })
}

export const ACTION_ICON: Record<string, string> = { read: '★', skim: '◐', optional: '○', skip: '–' }
export const ACTION_LABEL: Record<string, string> = { read: 'read', skim: 'skim', optional: 'optional', skip: 'skip' }
export const ACTION_CYCLE = ['read', 'skim', 'optional', 'skip'] as const

export function readingStatusLabel(status: string) {
  if (status === 'done') return 'Complete'
  if (status === 'in_progress') return 'In progress'
  return 'Unread'
}
