/**
 * AI answer text: Markdown, with paper citations [S0412, S0413] turned into "§3.2 ¶1" chips
 * that jump to the source, and web links come from provider citations (PLAN.md §5.5 citations).
 */
import type { Parent, Root } from 'hast'
import type { Nodes } from 'mdast'
import { fromMarkdown } from 'mdast-util-from-markdown'
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown'
import type { Message } from '../../lib/interactions'
import { splitMath, type MathSegment } from '../../lib/mathText'
import remarkGfm from 'remark-gfm'
import { MathFormula } from './MathText'
import { useReaderOptional } from './ReaderContext'
import { showReference, useSourceIndex } from './SourceIndex'

const CITE = /\[(S\d{4}(?:\s*(?:,|–|-)\s*S\d{4})*)\]/g

function codeRanges(node: Nodes, ranges: { start: number; end: number }[] = []) {
  if (node.type === 'code' || node.type === 'inlineCode' || node.type === 'html' || node.type === 'definition') {
    const start = node.position?.start.offset
    const end = node.position?.end.offset
    if (start != null && end != null) ranges.push({ start, end })
  } else if ('children' in node) {
    node.children.forEach((child) => codeRanges(child, ranges))
  }
  return ranges
}

/** Hide TeX from the Markdown parser so it cannot consume delimiters, underscores or table pipes. */
function answerMarkdown(text: string, linkCitations: (plain: string) => string) {
  const formulas = new Map<string, MathSegment>()
  let prefix = '\uE000'
  while (text.includes(prefix)) prefix += '\uE000'
  const markerPattern = new RegExp(`(${prefix}\\d+\uE001)`, 'u')
  const transform = (chunk: string) => splitMath(chunk).map((part) => {
    if (!part.math) return linkCitations(part.text)
    const marker = `${prefix}${formulas.size}\uE001`
    formulas.set(marker, part)
    return marker
  }).join('')

  let last = 0
  let markdown = ''
  for (const { start, end } of codeRanges(fromMarkdown(text))) {
    markdown += transform(text.slice(last, start)) + text.slice(start, end)
    last = end
  }
  markdown += transform(text.slice(last))

  function restoreFormulas(parent: Parent) {
    parent.children = parent.children.flatMap((node) => {
      if (node.type === 'element') restoreFormulas(node)
      if (node.type !== 'text' || !node.value.includes(prefix)) return [node]
      return node.value.split(markerPattern).filter(Boolean).map((value) => formulas.has(value)
        ? { type: 'element' as const, tagName: 'span', properties: { 'data-answer-math': value }, children: [] }
        : { type: 'text' as const, value })
    })
  }

  return { markdown, formulas, restore: () => (tree: Root) => restoreFormulas(tree) }
}

function webSourceLink({ url, title }: { url: string; title: string }) {
  let parsed: URL
  try {
    parsed = new URL(url)
  } catch {
    return null
  }
  if (!['https:', 'http:'].includes(parsed.protocol) || parsed.username || parsed.password) return null

  // Providers sometimes supply a search excerpt or raw formula in place of a title.
  const label = title.replace(/\s+/g, ' ').trim()
  const looksLikeExcerpt = /(?:\.{2,}|…|\bet al\.?)$/i.test(label) || label.length > 120
  const hasSourceMarkup = /\\(?:[a-z]+|[()[\]])|<\/?[a-z][^>]*>/i.test(label)
  if (label && !looksLikeExcerpt && !hasSourceMarkup) return { url, label }

  const host = parsed.hostname.replace(/^www\./i, '')
  const page = parsed.pathname.split('/').filter(Boolean).at(-1)
  const identifier = page && /^[a-z\d][a-z\d._-]{0,54}$/i.test(page) ? page : null
  return { url, label: identifier ? `${host} · ${identifier}` : host }
}

export function Answer({ text, citations }: { text: string; citations?: Message['citations'] }) {
  const idx = useSourceIndex()
  const detail = useReaderOptional()?.citationDetail ?? 'paragraph'
  // Turn citations into markdown links with a custom scheme the link renderer understands.
  const { markdown, formulas, restore } = answerMarkdown(text, (plain) => plain.replace(CITE, (_m, inner: string) => {
    const ids = (inner.match(/S\d{4}/g) ?? []).filter((x) => idx.sentences.has(x))
    if (ids.length === 0) return ''
    return ` [${idx.sentenceLabel(ids[0]).replace(/[[\]]/g, '')}](cite:${ids.join(',')})`
  }))
  const web = (citations?.web ?? []).map(webSourceLink).filter((source) => source != null)
  const status = citations?.web_status
  return (
    <div className="pm-answer text-sm leading-relaxed">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[restore]}
        urlTransform={(url) => url.startsWith('cite:') ? url : defaultUrlTransform(url)}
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
            return <>{children}</>
          },
          span: ({ node, children, ...props }) => {
            const marker = node?.properties['data-answer-math']
            const part = typeof marker === 'string' ? formulas.get(marker) : undefined
            return part ? <MathFormula tex={part.text} raw={part.raw} display={part.display} /> : <span {...props}>{children}</span>
          },
          img: ({ alt }) => alt ? <span>{alt}</span> : null,
        }}
      >
        {markdown}
      </ReactMarkdown>
      {web.length > 0 && (
        <div className="mt-3 border-t border-line-soft pt-2 text-xs">
          <p className="font-bold">{status === 'results' ? 'Web search results' : 'Web sources'}</p>
          <ul className="mt-1 space-y-1">
            {web.map(({ url, label }) => (
              <li key={url}>
                <a className="link break-words" href={url} target="_blank" rel="noopener noreferrer">{label} ↗</a>
              </li>
            ))}
          </ul>
        </div>
      )}
      {status === 'empty' && web.length === 0 && <p className="mt-2 hint">No web sources were returned for this answer.</p>}
      {status === 'failed' && <p className="mt-2 hint">{web.length ? 'Some web sources were unavailable.' : 'Web search failed for this answer.'}</p>}
    </div>
  )
}
