import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from '../api/client'
import type { components } from '../api/schema'

type S = components['schemas']
export type ReviewOverview = S['ReviewOverview']
export type QuizQuestion = S['QuizQuestion']
export type AnswerOut = S['AnswerOut']
export type CompareOut = S['CompareOut']
export type DueReading = S['DueReading']
export type ReviewNote = { id: number; label: string; body: string; quote: string; where: string; anchor: { sentence_ids?: string[]; figure_id?: string | null } }

export function useDue() {
  return useQuery({ queryKey: ['review-due'], queryFn: () => unwrap(api.GET('/api/review/due')) })
}

export function useOverview(readingId: number | null) {
  return useQuery({
    queryKey: ['review', readingId],
    enabled: readingId != null,
    queryFn: () => unwrap(api.GET('/api/readings/{reading_id}/review', { params: { path: { reading_id: readingId! } } })),
  })
}

export function useReviewNotes(readingId: number | null) {
  return useQuery({
    queryKey: ['review-notes', readingId],
    enabled: readingId != null,
    queryFn: () => unwrap(api.GET('/api/readings/{reading_id}/review/notes', { params: { path: { reading_id: readingId! } } })) as Promise<ReviewNote[]>,
  })
}

export function nextQuestions(readingId: number, scope: string, onlyNotes: boolean) {
  return unwrap(api.POST('/api/readings/{reading_id}/quiz/next', { params: { path: { reading_id: readingId } }, body: { scope, only_notes: onlyNotes } }))
}

export function answerQuestion(itemId: number, choice: number) {
  return unwrap(api.POST('/api/quiz/{item_id}/answer', { params: { path: { item_id: itemId } }, body: { choice } }))
}

export function useSavedQuestions(readingId: number) {
  return useQuery({
    queryKey: ['saved-questions', readingId],
    queryFn: () => unwrap(api.GET('/api/readings/{reading_id}/quiz/saved', { params: { path: { reading_id: readingId } } })),
  })
}

export function useSetQuestionSaved(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ itemId, saved }: { itemId: number; saved: boolean }) =>
      unwrap(api.PUT('/api/quiz/{item_id}/saved', { params: { path: { item_id: itemId } }, body: { saved } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['saved-questions', readingId] }),
  })
}

export function useCompare(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    meta: { inlineError: true },
    mutationFn: (body: { scope: string; text: string }) => unwrap(api.POST('/api/readings/{reading_id}/summary/compare', { params: { path: { reading_id: readingId } }, body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['review', readingId] }),
  })
}

export function useRemind(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (days: number) => unwrap(api.POST('/api/readings/{reading_id}/reminders', { params: { path: { reading_id: readingId } }, body: { days } })),
    onSuccess: (o) => {
      qc.setQueryData(['review', readingId], o)
      qc.invalidateQueries({ queryKey: ['review-due'] })
    },
  })
}
