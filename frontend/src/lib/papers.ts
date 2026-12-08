import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { ApiError, api, unwrap, type Job, type Paper, type Reading } from '../api/client'

export const keys = {
  readings: ['readings'] as const,
  reading: (id: number) => ['reading', id] as const,
  paper: (id: number) => ['paper', id] as const,
  source: (id: number) => ['source', id] as const,
  aiStatus: ['ai-status'] as const,
}

export function useReadings() {
  return useQuery({ queryKey: keys.readings, queryFn: () => unwrap(api.GET('/api/readings')) })
}

export function useReading(id: number) {
  return useQuery({
    queryKey: keys.reading(id),
    queryFn: () => unwrap(api.GET('/api/readings/{reading_id}', { params: { path: { reading_id: id } } })),
  })
}

const PROCESSING = new Set(['pending', 'fetching', 'parsing'])

/** Paper metadata; refetches every 2 s while it is still being processed. */
export function usePaper(id: number | null) {
  return useQuery({
    queryKey: keys.paper(id ?? 0),
    enabled: id != null,
    queryFn: () => unwrap(api.GET('/api/papers/{paper_id}', { params: { path: { paper_id: id! } } })),
    refetchInterval: (q) => (q.state.data && PROCESSING.has(q.state.data.status) ? 2000 : false),
  })
}

export function isProcessing(p: Paper | undefined) {
  return !!p && PROCESSING.has(p.status)
}

export function useSource(paperId: number | undefined) {
  return useQuery({
    queryKey: keys.source(paperId ?? 0),
    enabled: paperId != null,
    staleTime: Infinity, // parsed source never changes
    queryFn: () => unwrap(api.GET('/api/papers/{paper_id}/source', { params: { path: { paper_id: paperId! } } })),
  })
}

export function useAiStatus() {
  return useQuery({
    queryKey: keys.aiStatus,
    staleTime: 60_000,
    queryFn: () => unwrap(api.GET('/api/ai/status')) as Promise<{ enabled: boolean; reason?: string; dev_mode: boolean; study_feedback: boolean }>,
  })
}

/** Live job progress over server-sent events. */
export function useJobStream(jobId: number | null | undefined, enabled = true) {
  const [job, setJob] = useState<Job | null>(null)
  useEffect(() => {
    if (!jobId || !enabled) return
    const es = new EventSource(`/api/jobs/${jobId}/stream`)
    es.onmessage = (e) => {
      const data = JSON.parse(e.data) as Job
      setJob(data)
      if (data.status === 'done' || data.status === 'failed') es.close()
    }
    es.onerror = () => es.close()
    return () => es.close()
  }, [jobId, enabled])
  return job
}

export function useAddLink() {
  return useMutation({
    meta: { inlineError: true },
    mutationFn: (link: string) => unwrap(api.POST('/api/papers/link', { body: { link } })),
  })
}

export function useUpload() {
  return useMutation({
    meta: { inlineError: true },
    mutationFn: async (file: File): Promise<Paper> => {
      const form = new FormData()
      form.append('file', file)
      const res = await fetch('/api/papers/upload', { method: 'POST', body: form, credentials: 'include' })
      const body = await res.json().catch(() => ({}))
      if (!res.ok) throw new ApiError(res.status, body.detail ?? `Upload failed (${res.status})`)
      return body as Paper
    },
  })
}

export function useRetry() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (paperId: number) => unwrap(api.POST('/api/papers/{paper_id}/retry', { params: { path: { paper_id: paperId } } })),
    onSuccess: (p) => qc.setQueryData(keys.paper(p.id), p),
  })
}

export function useCreateReading() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (paperId: number) => unwrap(api.POST('/api/readings', { body: { paper_id: paperId } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.readings }),
  })
}

export function useRemoveReading() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => unwrap(api.DELETE('/api/readings/{reading_id}', { params: { path: { reading_id: id } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.readings }),
  })
}

export function savePosition(readingId: number, sectionId: string, sentenceId: string): Promise<Reading> {
  return unwrap(
    api.PATCH('/api/readings/{reading_id}/position', {
      params: { path: { reading_id: readingId } },
      body: { section_id: sectionId, sentence_id: sentenceId },
    }),
  )
}

export function sectionLabel(s: { number?: string | null; title: string }) {
  return s.number ? `${s.number} ${s.title}` : s.title
}
