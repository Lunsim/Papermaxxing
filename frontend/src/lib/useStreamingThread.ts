import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useRef, useState } from 'react'
import { invalidateThreads, streamSSE } from './interactions'

export type Live = { text: string; status: string | null; error: string | null }

/**
 * Drives one streaming conversation: start a request, show tokens as they arrive,
 * then refresh the saved thread. Used by both Explain and Ask.
 */
export function useStreamingThread(readingId: number) {
  const qc = useQueryClient()
  const [threadId, setThreadId] = useState<number | null>(null)
  const [live, setLive] = useState<Live | null>(null)
  const abort = useRef<(() => void) | null>(null)

  const start = useCallback(
    (url: string, body: unknown, opts?: { newThread?: boolean }) => {
      abort.current?.()
      if (opts?.newThread) setThreadId(null)
      setLive({ text: '', status: null, error: null })
      let tid: number | null = null
      abort.current = streamSSE(url, body, {
        onMeta: (d) => {
          tid = d.thread_id
          setThreadId(d.thread_id)
          invalidateThreads(qc, readingId, d.thread_id) // show the user's message right away
        },
        onStatus: (s) => setLive((l) => (l ? { ...l, status: s } : l)),
        onDelta: (t) => setLive((l) => (l ? { ...l, text: l.text + t, status: null } : l)),
        onDone: async () => {
          if (tid) await qc.invalidateQueries({ queryKey: ['thread', tid] })
          invalidateThreads(qc, readingId)
          setLive(null)
        },
        onError: (detail) => {
          setLive((l) => ({ text: l?.text ?? '', status: null, error: detail }))
          if (tid) invalidateThreads(qc, readingId, tid)
        },
      })
    },
    [qc, readingId],
  )

  const stop = useCallback(() => {
    abort.current?.()
    setLive(null)
  }, [])

  return { threadId, setThreadId, live, start, stop, busy: !!live && !live.error }
}
