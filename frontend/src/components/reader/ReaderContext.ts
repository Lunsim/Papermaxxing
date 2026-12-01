import { createContext, useContext } from 'react'
import type { Anchor } from '../../lib/interactions'

/** Reader-wide state and actions shared by the paper, toolbar, popovers and AI panel. */
export type ReaderState = {
  readingId: number
  highlighted: Set<string> // source sentence ids that are highlighted
  aiOn: boolean
  familiarity: string
  citationDetail: 'sentence' | 'paragraph'
  openExplain: (anchor: Anchor) => void
  openAsk: (anchor: Anchor | null) => void
  openNote: (anchor: Anchor) => void
}

export const ReaderCtx = createContext<ReaderState | null>(null)

export function useReader(): ReaderState {
  const ctx = useContext(ReaderCtx)
  if (!ctx) throw new Error('ReaderCtx missing')
  return ctx
}

/** Optional variant for components that also render outside the reader. */
export function useReaderOptional(): ReaderState | null {
  return useContext(ReaderCtx)
}
