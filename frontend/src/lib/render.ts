import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from '../api/client'
import type { components } from '../api/schema'
import { keys } from './papers'

type S = components['schemas']
export type RenderOut = S['RenderOut']
export type RenderSection = S['RenderSection']
export type Block = S['Block']
export type GenSentence = S['GenSentence']
export type Term = S['Term']

export const renderKey = (readingId: number) => ['render', readingId] as const

const BUSY = new Set(['queued', 'generating'])

/** The current render version; polls while sections are being written or terms are pending. */
export function useRender(readingId: number) {
  return useQuery({
    queryKey: renderKey(readingId),
    queryFn: () => unwrap(api.GET('/api/readings/{reading_id}/render', { params: { path: { reading_id: readingId } } })),
    refetchInterval: (q) => {
      const d = q.state.data
      if (!d) return false
      return d.sections.some((s) => BUSY.has(s.status)) || d.terms_status === 'pending' ? 1500 : false
    },
  })
}

export function ensureSections(rvId: number, sectionIds: string[], forceAi = false) {
  return unwrap(api.POST('/api/renders/{rv_id}/ensure', { params: { path: { rv_id: rvId } }, body: { section_ids: sectionIds, force_ai: forceAi } }))
}

export function useActivateRender(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (rvId: number) => unwrap(api.POST('/api/renders/{rv_id}/activate', { params: { path: { rv_id: rvId } } })),
    onSuccess: async (r) => {
      await qc.invalidateQueries({ queryKey: keys.reading(readingId) })
      qc.setQueryData(renderKey(readingId), r)
    },
  })
}

export function useRerender(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => unwrap(api.POST('/api/readings/{reading_id}/render', { params: { path: { reading_id: readingId } } })),
    onSuccess: (r) => qc.setQueryData(renderKey(readingId), r),
  })
}

export function useExpandParagraph(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ rvId, paragraphId }: { rvId: number; paragraphId: string }) =>
      unwrap(api.POST('/api/renders/{rv_id}/expand', { params: { path: { rv_id: rvId } }, body: { paragraph_id: paragraphId } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: renderKey(readingId) }),
  })
}

export function useRemoveBlock(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ rvId, blockId }: { rvId: number; blockId: string }) =>
      unwrap(api.DELETE('/api/renders/{rv_id}/blocks/{block_id}', { params: { path: { rv_id: rvId, block_id: blockId } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: renderKey(readingId) }),
  })
}

export function invalidateReading(qc: ReturnType<typeof useQueryClient>, readingId: number) {
  qc.invalidateQueries({ queryKey: renderKey(readingId) })
  qc.invalidateQueries({ queryKey: keys.reading(readingId) })
}

export const PRESENTATION_LABEL: Record<string, string> = { original: 'Original', expanded: 'AI-expanded', summarized: 'AI-summarized' }
