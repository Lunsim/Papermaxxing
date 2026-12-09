import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, unwrap } from '../api/client'
import type { components } from '../api/schema'

type S = components['schemas']
export type Anchor = S['Anchor-Output']
export type Controls = S['Controls']
export type AnswerSettings = {
  length: NonNullable<Controls['length']>
  depth: NonNullable<Controls['depth']>
  external: boolean
}

export const DEFAULT_ANSWER_CONTROLS: Controls = { length: null, depth: null, style: null, style_custom: null, external: null }

export function answerSettingsSummary({ length, depth, external }: AnswerSettings) {
  const capitalize = (value: string) => value[0].toUpperCase() + value.slice(1)
  return [capitalize(length), capitalize(depth), external ? '+ Web' : 'Paper only'].join(' · ')
}

export type Highlight = S['HighlightOut']
export type Note = S['NoteOut']
export type NoteLabel = S['NoteIn']['label']
export type ReaderNoteLabel = Exclude<NoteLabel, 'from_ai'>
export type ThreadSummary = S['ThreadSummary']
export type Thread = S['ThreadOut']
export type Message = S['MessageOut']
export type Definition = S['DefinitionOut']

const hk = (r: number) => ['highlights', r] as const
const nk = (r: number) => ['notes', r] as const
const tk = (r: number) => ['threads', r] as const
export const threadKey = (t: number) => ['thread', t] as const

// ---------------- highlights ----------------

export function useHighlights(readingId: number) {
  return useQuery({ queryKey: hk(readingId), queryFn: () => unwrap(api.GET('/api/readings/{reading_id}/highlights', { params: { path: { reading_id: readingId } } })) })
}

export function useAddHighlight(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (anchor: Anchor) => unwrap(api.POST('/api/readings/{reading_id}/highlights', { params: { path: { reading_id: readingId } }, body: { anchor, color: 'yellow' } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: hk(readingId) }),
  })
}

export function useRemoveHighlights(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (ids: number[]) => {
      for (const hid of ids) await unwrap(api.DELETE('/api/highlights/{hid}', { params: { path: { hid } } }))
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: hk(readingId) }),
  })
}

// ---------------- notes ----------------

export function useNotes(readingId: number) {
  return useQuery({ queryKey: nk(readingId), queryFn: () => unwrap(api.GET('/api/readings/{reading_id}/notes', { params: { path: { reading_id: readingId } } })) })
}

export function useAddNote(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { anchor: Anchor | null; label: NoteLabel; body: string; origin: 'user' | 'ai' | 'definition' }) =>
      unwrap(api.POST('/api/readings/{reading_id}/notes', { params: { path: { reading_id: readingId } }, body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: nk(readingId) }),
  })
}

export function useUpdateNote(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number; label?: NoteLabel; body?: string }) =>
      unwrap(api.PATCH('/api/notes/{nid}', { params: { path: { nid: id } }, body: { label: body.label ?? null, body: body.body ?? null } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: nk(readingId) }),
  })
}

export function useDeleteNote(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => unwrap(api.DELETE('/api/notes/{nid}', { params: { path: { nid: id } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: nk(readingId) }),
  })
}

export function refineNote(id: number) {
  return unwrap(api.POST('/api/notes/{nid}/refine', { params: { path: { nid: id } } }))
}

export function useAcceptRefine(readingId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: string }) => unwrap(api.POST('/api/notes/{nid}/accept-refine', { params: { path: { nid: id } }, body: { body, label: null } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: nk(readingId) }),
  })
}

export function useQuestionsFromNotes(readingId: number) {
  return useMutation({
    mutationFn: (noteIds: number[] | null) =>
      unwrap(api.POST('/api/readings/{reading_id}/notes/questions', { params: { path: { reading_id: readingId } }, body: { note_ids: noteIds } })),
  })
}

// ---------------- threads ----------------

export function useThreads(readingId: number) {
  return useQuery({ queryKey: tk(readingId), queryFn: () => unwrap(api.GET('/api/readings/{reading_id}/threads', { params: { path: { reading_id: readingId } } })) })
}

export function useThread(threadId: number | null) {
  return useQuery({
    queryKey: threadKey(threadId ?? 0),
    enabled: threadId != null,
    queryFn: () => unwrap(api.GET('/api/threads/{tid}', { params: { path: { tid: threadId! } } })),
  })
}

export function invalidateThreads(qc: ReturnType<typeof useQueryClient>, readingId: number, threadId?: number) {
  qc.invalidateQueries({ queryKey: tk(readingId) })
  if (threadId) qc.invalidateQueries({ queryKey: threadKey(threadId) })
}

export type StreamHandlers = {
  onMeta?: (d: { thread_id: number; message_id: number }) => void
  onDelta?: (text: string) => void
  onStatus?: (text: string) => void
  onDone?: (d: { message_id: number; content: string; citations: { paper: string[]; web: { title: string; url: string }[] } }) => void
  onError?: (detail: string) => void
}

/** POST that returns server-sent events (Explain / Ask). Returns an abort function. */
export function streamSSE(url: string, body: unknown, h: StreamHandlers): () => void {
  const ctrl = new AbortController()
  ;(async () => {
    try {
      const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), credentials: 'include', signal: ctrl.signal })
      if (!res.ok || !res.body) {
        const err = await res.json().catch(() => ({}))
        h.onError?.(err.detail ?? `Request failed (${res.status})`)
        return
      }
      const reader = res.body.getReader()
      const dec = new TextDecoder()
      let buf = ''
      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        buf += dec.decode(value, { stream: true })
        let idx
        while ((idx = buf.indexOf('\n\n')) >= 0) {
          const chunk = buf.slice(0, idx)
          buf = buf.slice(idx + 2)
          const ev = /^event: (.*)$/m.exec(chunk)?.[1]
          const data = /^data: (.*)$/m.exec(chunk)?.[1]
          if (!ev || !data) continue
          const d = JSON.parse(data)
          if (ev === 'meta') h.onMeta?.(d)
          else if (ev === 'delta') h.onDelta?.(d.text)
          else if (ev === 'status') h.onStatus?.(d.text)
          else if (ev === 'done') h.onDone?.(d)
          else if (ev === 'error') h.onError?.(d.detail ?? 'Something went wrong.')
        }
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') h.onError?.('Connection lost. Try again.')
    }
  })()
  return () => ctrl.abort()
}

// ---------------- definitions & feedback ----------------

/** Popup definition re-written at another level (after 👎 too technical / too basic). */
export function useDefinition(readingId: number, term: string, level: 'new' | 'some' | 'expert' | null, current: string, reason: string | null) {
  return useQuery({
    queryKey: ['definition', readingId, term.toLowerCase(), level],
    enabled: level != null,
    staleTime: Infinity,
    retry: false,
    queryFn: () =>
      unwrap(api.GET('/api/readings/{reading_id}/definitions', { params: { path: { reading_id: readingId }, query: { term, level: level!, current, reason } } })),
  })
}

export function sendFeedback(body: { target_type: 'definition' | 'message'; target_id: string; value: 'helpful' | 'not_helpful'; reason?: string | null; reading_id?: number | null }) {
  return unwrap(api.POST('/api/feedback', { body: { reason: null, reading_id: null, ...body } }))
}

export const NOTE_LABELS = [
  { value: 'general', label: 'General' },
  { value: 'key_idea', label: 'Key idea' },
  { value: 'question', label: 'Question to revisit' },
  { value: 'method', label: 'Method detail' },
] as const satisfies ReadonlyArray<{ value: ReaderNoteLabel; label: string }>

export const NOTE_LABEL_TEXT: Record<string, string> = Object.fromEntries(NOTE_LABELS.map(({ value, label }) => [value, label]))
NOTE_LABEL_TEXT.from_ai = NOTE_LABEL_TEXT.key_idea
