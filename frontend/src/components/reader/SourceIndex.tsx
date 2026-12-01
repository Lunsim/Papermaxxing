/**
 * Lookups over the parsed paper shared by every reader component: sentence text, labels
 * like "§3.2 ¶1 · p. 4", hard-word matching, and flashSource() to jump to original text.
 */
import { createContext, useContext } from 'react'
import type { Figure, Paragraph, Section, Sentence, SourceDoc } from '../../api/client'
import type { Term } from '../../lib/render'

export type SourceIndex = {
  source: SourceDoc
  sentences: Map<string, Sentence>
  paragraphs: Map<string, Paragraph>
  sections: Map<string, Section>
  figures: Map<string, Figure>
  parIndex: Map<string, number> // paragraph -> 1-based index within its section
  sentenceLabel: (sid: string) => string
  terms: TermIndex | null
}

export type TermIndex = { regex: RegExp; bySurface: Map<string, Term> }

export function buildIndex(source: SourceDoc, terms: Term[]): SourceIndex {
  const sentences = new Map(source.sentences.map((s) => [s.id, s]))
  const paragraphs = new Map(source.paragraphs.map((p) => [p.id, p]))
  const sections = new Map(source.sections.map((s) => [s.id, s]))
  const figures = new Map(source.figures.map((f) => [f.id, f]))
  const parIndex = new Map<string, number>()
  for (const sec of source.sections) {
    let n = 0
    for (const pid of sec.paragraph_ids) {
      const p = paragraphs.get(pid)
      if (p && (p.kind === 'text' || p.kind === 'list_item')) parIndex.set(pid, ++n)
    }
  }
  const sentenceLabel = (sid: string) => {
    const s = sentences.get(sid)
    if (!s) return ''
    const p = paragraphs.get(s.paragraph_id)
    const sec = p ? sections.get(p.section_id) : undefined
    const secLabel = sec ? (sec.number ? `§${sec.number}` : sec.title) : ''
    const par = p ? (p.kind === 'caption' ? 'caption' : parIndex.get(p.id) ? `¶${parIndex.get(p.id)}` : '') : ''
    return [secLabel, par].filter(Boolean).join(' ') + (s.page ? ` · p. ${s.page}` : '')
  }
  return { source, sentences, paragraphs, sections, figures, parIndex, sentenceLabel, terms: buildTermIndex(terms) }
}

function buildTermIndex(terms: Term[]): TermIndex | null {
  const bySurface = new Map<string, Term>()
  for (const t of terms) for (const s of t.surface_forms) if (s.length >= 2 && !bySurface.has(s)) bySurface.set(s, t)
  if (bySurface.size === 0) return null
  const escaped = [...bySurface.keys()].sort((a, b) => b.length - a.length).map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  return { regex: new RegExp(`(?<![\\w-])(${escaped.join('|')})(?![\\w-])`, 'g'), bySurface }
}

export const SourceCtx = createContext<SourceIndex | null>(null)

export function useSourceIndex(): SourceIndex {
  const ctx = useContext(SourceCtx)
  if (!ctx) throw new Error('SourceCtx missing')
  return ctx
}

/** Scroll to and briefly highlight the text that contains these source sentences. */
export function flashSource(ids: string[]) {
  for (const id of ids) {
    const el = document.querySelector<HTMLElement>(`[data-sid="${id}"]`) ?? document.querySelector<HTMLElement>(`[data-srcs~="${id}"]`)
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' })
      el.classList.add('pm-flash')
      setTimeout(() => el.classList.remove('pm-flash'), 1600)
      return true
    }
  }
  return false
}

/**
 * Show where a reference points (PLAN.md §5.5 citations): scroll to it and keep it highlighted
 * (light blue) until the reader clicks elsewhere. `detail` = highlight the exact sentence(s) or
 * the whole paragraph / AI block that contains them (a preference).
 */
export function showReference(ids: string[], detail: 'sentence' | 'paragraph' = 'paragraph') {
  clearReference()
  const targets = new Set<HTMLElement>()
  for (const id of ids) {
    const orig = document.querySelector<HTMLElement>(`[data-sid="${id}"]`)
    if (orig) {
      targets.add(detail === 'paragraph' ? (orig.closest<HTMLElement>('[data-pid], figcaption') ?? orig) : orig)
      continue
    }
    // AI-written text that came from this sentence
    document.querySelectorAll<HTMLElement>(`[data-srcs~="${id}"]`).forEach((el) => {
      targets.add(detail === 'paragraph' ? (el.closest<HTMLElement>('[data-block]') ?? el) : el)
    })
  }
  const list = [...targets]
  if (!list.length) return false
  list.forEach((el) => el.classList.add('pm-ref'))
  list[0].scrollIntoView({ behavior: 'smooth', block: 'center' })
  const clear = (e: Event) => {
    if (e instanceof KeyboardEvent && e.key !== 'Escape') return
    if (e instanceof MouseEvent && (e.target as HTMLElement).closest('[data-ref-chip]')) return
    clearReference()
  }
  setTimeout(() => {
    document.addEventListener('mousedown', clear, { once: true })
    document.addEventListener('keydown', clear, { once: true })
  }, 0)
  return true
}

export function clearReference() {
  document.querySelectorAll('.pm-ref').forEach((el) => el.classList.remove('pm-ref'))
}

/** Go to what an anchor points at: a whole figure, or source sentences. */
export function goToAnchor(anchor: { figure_id?: string | null; sentence_ids: string[] }, detail: 'sentence' | 'paragraph' = 'paragraph') {
  if (anchor.figure_id) {
    const el = document.getElementById(anchor.figure_id)
    if (el) {
      clearReference()
      el.classList.add('pm-ref')
      el.scrollIntoView({ behavior: 'smooth', block: 'center' })
      setTimeout(() => document.addEventListener('mousedown', () => clearReference(), { once: true }), 0)
      return true
    }
  }
  return showReference(anchor.sentence_ids, detail)
}
