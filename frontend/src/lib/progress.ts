import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from '../api/client'
import type { Reading } from '../api/client'
import type { components } from '../api/schema'
import { keys } from './papers'

export type Progress = components['schemas']['ProgressOut']
export const progressKey = (r: number) => ['progress', r] as const

export function useProgress(readingId: number) {
  return useQuery({ queryKey: progressKey(readingId), queryFn: () => unwrap(api.GET('/api/readings/{reading_id}/progress', { params: { path: { reading_id: readingId } } })) })
}

// When the reader last ticked something, per reading: background reports that started earlier must not
// overwrite the screen with their (older) snapshot.
const lastTick = new Map<number, number>()

export function reportVisibility(readingId: number, visible: Record<string, number>, qc: ReturnType<typeof useQueryClient>) {
  const startedAt = Date.now()
  return unwrap(api.POST('/api/readings/{reading_id}/progress', { params: { path: { reading_id: readingId } }, body: { visible } })).then((p) => {
    const previous = qc.getQueryData<Progress>(progressKey(readingId))
    if ((lastTick.get(readingId) ?? 0) >= startedAt) qc.invalidateQueries({ queryKey: progressKey(readingId) })
    else qc.setQueryData(progressKey(readingId), p)
    const statusChanged = qc.getQueryData<Reading>(keys.reading(readingId))?.status === 'not_started'
    if (statusChanged) qc.invalidateQueries({ queryKey: keys.reading(readingId) })
    if (statusChanged || previous?.goal_progress !== p.goal_progress) qc.invalidateQueries({ queryKey: keys.readings })
    return p
  })
}

function useSetProgress(readingId: number) {
  const qc = useQueryClient()
  return (p: Progress) => {
    qc.setQueryData(progressKey(readingId), p)
    qc.invalidateQueries({ queryKey: keys.readings })
  }
}

export function useTickSection(readingId: number) {
  const set = useSetProgress(readingId)
  return useMutation({
    onMutate: () => void lastTick.set(readingId, Date.now()),
    mutationFn: ({ sectionId, done }: { sectionId: string; done: boolean }) =>
      unwrap(api.PUT('/api/readings/{reading_id}/sections/{section_id}', { params: { path: { reading_id: readingId, section_id: sectionId } }, body: { done } })),
    onSuccess: set,
  })
}

export function useTickGoal(readingId: number) {
  const set = useSetProgress(readingId)
  return useMutation({
    onMutate: () => void lastTick.set(readingId, Date.now()),
    mutationFn: ({ index, done }: { index: number; done: boolean }) =>
      unwrap(api.PUT('/api/readings/{reading_id}/goals/{index}', { params: { path: { reading_id: readingId, index } }, body: { done } })),
    onSuccess: set,
  })
}

export function useMarkDone(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => unwrap(api.POST('/api/readings/{reading_id}/done', { params: { path: { reading_id: readingId } } })),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: keys.readings })
      qc.invalidateQueries({ queryKey: keys.reading(readingId) })
    },
  })
}

export function useReadingMemory(readingId: number) {
  return useQuery({ queryKey: ['reading-memory', readingId], queryFn: () => unwrap(api.GET('/api/readings/{reading_id}/memory', { params: { path: { reading_id: readingId } } })) })
}

export function useSaveReadingMemory(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (text: string) => unwrap(api.PUT('/api/readings/{reading_id}/memory', { params: { path: { reading_id: readingId } }, body: { text } })),
    onSuccess: (m) => qc.setQueryData(['reading-memory', readingId], m),
  })
}
