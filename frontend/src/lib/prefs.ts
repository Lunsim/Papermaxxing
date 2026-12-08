import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap, type Preferences } from '../api/client'
import type { components } from '../api/schema'

export type Topic = components['schemas']['Topic']
export type PreviewOut = components['schemas']['PreviewOut']
export type PreviewRequest = components['schemas']['PreviewRequest']

export const PREFS_KEY = ['prefs'] as const

export const CITATION_DETAIL_OPTIONS = [
  { value: 'paragraph', label: 'Whole paragraph' },
  { value: 'sentence', label: 'Exact sentence' },
] as const

export function usePrefs() {
  return useQuery({ queryKey: PREFS_KEY, queryFn: () => unwrap(api.GET('/api/me/prefs')) })
}

export function useSavePrefs() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (data: Preferences) => unwrap(api.PUT('/api/me/prefs', { body: data })),
    onSuccess: (p) => qc.setQueryData(PREFS_KEY, p),
  })
}

export function useTopics() {
  return useQuery({ queryKey: ['topics'], staleTime: Infinity, queryFn: () => unwrap(api.GET('/api/topics')) })
}

export function useMemoryDoc() {
  return useQuery({ queryKey: ['memory'], queryFn: () => unwrap(api.GET('/api/me/memory')) })
}

export function useSaveMemory() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (text: string) => unwrap(api.PUT('/api/me/memory', { body: { text } })),
    onSuccess: (m) => qc.setQueryData(['memory'], m),
  })
}

/** Flatten the topic tree into searchable entries with their path. */
export function flattenTopics(tree: Topic[], path: string[] = []): { name: string; path: string }[] {
  return tree.flatMap((t) => [{ name: t.name, path: path.join(' › ') }, ...flattenTopics(t.children, [...path, t.name])])
}

// ---- labels shared by Preferences, onboarding and paper settings ----

export const ROLE_OPTIONS = [
  { value: 'undergrad', label: 'Undergrad' },
  { value: 'masters', label: "Master's" },
  { value: 'phd', label: 'PhD' },
  { value: 'researcher', label: 'Researcher' },
  { value: 'other', label: 'Other' },
] as const

export const LEVEL_OPTIONS = [
  { value: 'new', label: 'New' },
  { value: 'some', label: 'Some' },
  { value: 'expert', label: 'Expert' },
] as const

export const GOAL_OPTIONS = [
  { value: 'main_idea', label: 'Get the main idea', short: 'Main idea' },
  { value: 'how_it_works', label: 'Learn how it works (methods, details)', short: 'How it works' },
  { value: 'ideas_for_my_work', label: 'Find ideas for my own work', short: 'Ideas for my work' },
  { value: 'worth_reading', label: "Check if it's worth reading", short: 'Worth reading?' },
  { value: 'full_paper', label: 'Read the full paper', short: 'Full paper' },
] as const

export const PRESENTATION_OPTIONS = [
  { value: 'original', label: 'Original content', hint: 'The paper as written. Ask the AI to expand any paragraph when you need it.' },
  { value: 'expanded', label: 'AI-expanded', hint: 'Every original sentence, plus short explanations after the hard parts.' },
  { value: 'summarized', label: 'AI-summarized', hint: 'Shorter, simpler sentences that keep the key claims and numbers.' },
] as const

export const EXPLAIN_OPTIONS = [
  { value: 'plain', label: 'Plain words' },
  { value: 'examples', label: 'Examples' },
  { value: 'math', label: 'Math' },
] as const

export const LENGTH_OPTIONS = [
  { value: 'short', label: 'Short' },
  { value: 'medium', label: 'Medium' },
  { value: 'long', label: 'Long' },
] as const

export const TIME_OPTIONS = [
  { value: 15, label: '15 min' },
  { value: 30, label: '30 min' },
  { value: 60, label: '1 hour+' },
]

export function labelOf<T extends { value: string; label: string }>(opts: readonly T[], v: string | null | undefined) {
  return opts.find((o) => o.value === v)?.label ?? ''
}
