/**
 * AI answer text: Markdown, with paper citations [S0412, S0413] turned into "§3.2 ¶1" chips
 * that jump to the source, and web links shown as external chips (PLAN.md §5.5 citations).
 */
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { useReaderOptional } from './ReaderContext'
import { showReference, useSourceIndex } from './SourceIndex'

const CITE = /\[(S\d{4}(?:\s*(?:,|–|-)\s*S\d{4})*)\]/g

export function Answer({ text }: { text: string }) {
  const idx = useSourceIndex()
  const detail = useReaderOptional()?.citationDetail ?? 'paragraph'
  // Turn citations into markdown links with a custom scheme the link renderer understands.
  const md = text.replace(CITE, (_m, inner: string) => {
    const ids = (inner.match(/S\d{4}/g) ?? []).filter((x) => idx.sentences.has(x))
    if (ids.length === 0) return ''
    return ` [${idx.sentenceLabel(ids[0]).replace(/[[\]]/g, '')}](cite:${ids.join(',')})`
  })
  return (
    <div className="pm-answer text-sm leading-relaxed">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        urlTransform={(u) => u}
        components={{
          a: ({ href, children }) => {
            if (href?.startsWith('cite:')) {
              const ids = href.slice(5).split(',')
              return (
                <button
                  type="button"
                  data-ref-chip
                  onClick={() => showReference(ids, detail)}
                  title={ids.map((id) => idx.sentences.get(id)?.text).join(' ')}
                  className="mx-0.5 inline-block border border-line px-1 align-baseline text-[11px] leading-4 hover:bg-surface"
                >
                  {children} ↗
                </button>
              )
            }
            let host = ''
            try {
              host = new URL(href ?? '').hostname.replace(/^www\./, '')
            } catch {
              host = ''
            }
            return (
              <a href={href} target="_blank" rel="noreferrer" title={href} className="mx-0.5 inline-block border border-dashed border-line px-1 align-baseline text-[11px] leading-4 no-underline hover:bg-surface">
                🌐 {host || children}
              </a>
            )
          },
        }}
      >
        {md}
      </ReactMarkdown>
    </div>
  )
}
