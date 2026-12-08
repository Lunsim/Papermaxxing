/**
 * Reading blocks (PLAN.md §5.5). Original sentences are <span data-sid="S0412">; AI-written
 * sentences carry data-gid and the source ids they came from, so selection, notes and
 * citations (M4) can always anchor to the original paper.
 */
import { useState } from 'react'
import type { Figure, Paragraph, Section } from '../../api/client'
import type { Anchor } from '../../lib/interactions'
import { sectionLabel } from '../../lib/papers'
import type { Block, GenSentence } from '../../lib/render'
import { markTerms, type TermMarks } from './markTerms'
import { MathText } from './MathText'
import { FigureRegionDialog } from './FigureRegionDialog'
import { useReaderOptional } from './ReaderContext'
import { showReference, useSourceIndex } from './SourceIndex'

export function SectionHeading({ section }: { section: Section }) {
  const Tag = section.level <= 1 ? 'h2' : 'h3'
  return (
    <Tag
      id={section.id}
      data-block
      data-section={section.id}
      className={`scroll-mt-6 font-bold ${section.level <= 1 ? 'mt-10 mb-3 text-lg' : 'mt-7 mb-2 text-base'}`}
    >
      <MathText text={sectionLabel(section)} />
    </Tag>
  )
}

/** Original sentences, with hard words marked (first mention per section). */
export function SentenceSpans({ ids, marks }: { ids: string[]; marks?: TermMarks }) {
  const idx = useSourceIndex()
  const hl = useReaderOptional()?.highlighted
  return (
    <>
      {ids.map((id, i) => (
        <span key={id}>
          <span data-sid={id} data-sentence-text={idx.sentences.get(id)?.text ?? ''} id={id} className={`cursor-pointer rounded-[2px] transition-colors ${hl?.has(id) ? 'pm-hl' : 'hover:bg-[var(--hl-note)]'}`}>
            {markTerms(idx.sentences.get(id)?.text ?? '', idx, marks?.get(id))}
          </span>
          {i < ids.length - 1 ? ' ' : ''}
        </span>
      ))}
    </>
  )
}

export function ParagraphBlock({ paragraph, marks, onExpand, expanding }: { paragraph: Paragraph; marks?: TermMarks; onExpand?: () => void; expanding?: boolean }) {
  const idx = useSourceIndex()
  const firstText = paragraph.sentence_ids.map((id) => idx.sentences.get(id)?.text ?? '').find((text) => text.trim()) ?? ''
  const hasBullet = /^\s*[•●▪◦‣∙]/u.test(firstText)
  const common = {
    'data-pid': paragraph.id,
    'data-block': true,
    'data-section': paragraph.section_id,
    'data-anchor': paragraph.sentence_ids[0],
  }
  if (paragraph.kind === 'equation') {
    return (
      <div {...common} className="my-4 text-center leading-relaxed">
        <SentenceSpans ids={paragraph.sentence_ids} />
      </div>
    )
  }
  if (paragraph.kind === 'footnote') {
    return (
      <p {...common} className="mb-2 text-xs text-muted">
        <SentenceSpans ids={paragraph.sentence_ids} />
      </p>
    )
  }
  return (
    <div {...common} className="relative mb-3">
      {onExpand && (
        <button
          type="button"
          onClick={onExpand}
          disabled={expanding}
          aria-label="Expand paragraph"
          title="Expand paragraph in simpler terms"
          className="absolute -left-7 top-0.5 flex h-6 w-6 items-center justify-center rounded text-xs text-muted opacity-45 transition-colors hover:bg-surface hover:text-fg hover:opacity-100 focus-visible:opacity-100 focus-visible:outline focus-visible:outline-1 disabled:opacity-100"
        >
          <span aria-hidden>{expanding ? '…' : '✦'}</span>
        </button>
      )}
      <p className={`leading-[1.75] ${paragraph.kind === 'list_item' ? 'pl-5 -indent-3' : ''}`}>
        {paragraph.kind === 'list_item' && !hasBullet && <span aria-hidden>•&nbsp;&nbsp;</span>}
        <SentenceSpans ids={paragraph.sentence_ids} marks={marks} />
      </p>
    </div>
  )
}

export function FigureBlock({ figure, paperId }: { figure: Figure; paperId: number }) {
  const [showImage, setShowImage] = useState(!figure.table_markdown)
  const src = figure.image ? `/api/papers/${paperId}/figures/${figure.image}` : null

  if (figure.kind === 'equation') {
    return src ? (
      <div id={figure.id} data-section={figure.section_id} className="my-4 flex justify-center">
        <img src={src} alt="Equation" className="max-h-24 max-w-full bg-white p-1" style={{ width: (figure.width ?? 400) / 2.2 }} />
      </div>
    ) : null
  }

  return (
    <figure id={figure.id} data-block data-section={figure.section_id} data-anchor={figure.caption_sentence_ids[0]} className="group/fig my-7 scroll-mt-6">
      {/* One row above the figure: Table / Original image switch on the left, actions on the right (nothing overlaps). */}
      <div className="mb-2 flex min-h-[26px] items-center gap-3 text-xs">
        {figure.kind === 'table' && figure.table_markdown && src && (
          <span className="flex gap-2">
            <button className={`link ${!showImage ? 'font-bold' : 'text-muted'}`} aria-pressed={!showImage} onClick={() => setShowImage(false)}>
              Table
            </button>
            <button className={`link ${showImage ? 'font-bold' : 'text-muted'}`} aria-pressed={showImage} onClick={() => setShowImage(true)}>
              Original image
            </button>
          </span>
        )}
        <FigureActions figure={figure} src={src} />
      </div>
      {showImage && src ? (
        <div className="flex justify-center">
          <img src={src} alt={figure.label ?? 'Figure'} loading="lazy" className="max-w-full bg-white p-2 object-contain" style={{ width: Math.min((figure.width ?? 800) / 2, 640), maxHeight: 'min(75vh, 720px)' }} />
        </div>
      ) : (
        figure.table_markdown && <MarkdownTable md={figure.table_markdown} />
      )}
      {figure.caption && (
        <figcaption className="mx-auto mt-3 max-w-xl text-center text-xs leading-relaxed text-muted">
          {figure.caption_sentence_ids.length ? <SentenceSpans ids={figure.caption_sentence_ids} /> : <MathText text={figure.caption} />}
        </figcaption>
      )}
    </figure>
  )
}

function FigureActions({ figure, src }: { figure: Figure; src: string | null }) {
  const reader = useReaderOptional()
  const [selecting, setSelecting] = useState(false)
  if (!reader) return null
  const label = figure.label ?? (figure.kind === 'table' ? 'Table' : 'Figure')
  const anchor: Anchor = {
    kind: 'figure',
    figure_id: figure.id,
    figure_region: null,
    sentence_ids: figure.caption_sentence_ids,
    quote: label,
    section_id: figure.section_id ?? null,
    term: null,
    note_id: null,
  }
  const btn = 'border-r border-line px-2.5 py-1 last:border-r-0 hover:bg-surface'
  return (
    <>
      <div className="pop ml-auto flex flex-wrap text-xs opacity-0 transition-opacity focus-within:opacity-100 group-hover/fig:opacity-100 [@media(hover:none)]:opacity-100">
        {reader.aiOn && (
          <>
            <button type="button" className={btn} onClick={() => reader.openExplain(anchor)}>
              Explain {figure.kind === 'table' ? 'table' : 'figure'}
            </button>
            <button type="button" className={btn} onClick={() => reader.openAsk(anchor)}>
              Ask about it
            </button>
            {src && <button type="button" className={btn} onClick={() => setSelecting(true)}>Select region</button>}
          </>
        )}
        <button type="button" className={btn} onClick={() => reader.openNote(anchor)}>Note</button>
      </div>
      {selecting && src && (
        <FigureRegionDialog
          label={label}
          src={src}
          onClose={() => setSelecting(false)}
          onSelect={(figure_region) => {
            setSelecting(false)
            reader.openAsk({ ...anchor, figure_region, quote: `${label} · selected region` })
          }}
        />
      )}
    </>
  )
}

// ---------------- AI-written blocks ----------------

/** One AI sentence (its sources show via "↗ Original"). Flags warn about weak grounding. */
function GenSentenceSpan({ s, marks }: { s: GenSentence; marks?: TermMarks }) {
  const idx = useSourceIndex()
  const hl = useReaderOptional()?.highlighted
  const highlighted = !!hl && s.src.some((x) => hl.has(x))
  const noSource = s.flags.includes('no_source')
  const checkNumbers = s.flags.includes('check_numbers')
  return (
    <span>
      <span
        data-gid={s.id}
        data-srcs={s.src.join(' ')}
        data-sentence-text={s.text}
        className={`rounded-[2px] transition-colors ${s.src.length ? 'cursor-pointer' : ''} ${highlighted ? 'pm-hl' : s.src.length ? 'hover:bg-[var(--hl-note)]' : ''} ${noSource ? 'underline decoration-dotted decoration-muted underline-offset-4' : ''}`}
      >
        {markTerms(s.text, idx, marks?.get(s.id))}
      </span>
      {checkNumbers && (
        <sup className="ml-0.5 cursor-help text-[11px] text-muted" title="A number here wasn't found in the cited sentences. Check it against the original.">
          ?
        </sup>
      )}
    </span>
  )
}

function GenSentences({ sentences, marks }: { sentences: GenSentence[]; marks?: TermMarks }) {
  return (
    <>
      {sentences.map((s, i) => (
        <span key={s.id}>
          <GenSentenceSpan s={s} marks={marks} />
          {i < sentences.length - 1 ? ' ' : ''}
        </span>
      ))}
    </>
  )
}

/** "↗ Original": expand the cited source sentences inline (PLAN.md §5.5 source links). */
function ShowOriginal({ sentences }: { sentences: GenSentence[] }) {
  const [open, setOpen] = useState(false)
  const idx = useSourceIndex()
  const detail = useReaderOptional()?.citationDetail
  const ids = [...new Set(sentences.flatMap((s) => s.src))].sort()
  if (ids.length === 0) return null
  return (
    <>
      <button type="button" className="ml-1 whitespace-nowrap text-[11px] text-muted underline-offset-2 hover:underline" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        {open ? '↙ Hide original' : '↗ Original'}
      </button>
      {open && (
        <span className="my-2 block border-l-2 border-line bg-surface px-3 py-2 text-sm leading-relaxed">
          <span className="mb-1 block label">Original text · {idx.sentenceLabel(ids[0])}</span>
          {ids.map((id) => (
            <span key={id} className="mr-1">
              <MathText text={idx.sentences.get(id)?.text ?? ''} />
            </span>
          ))}
          <button type="button" className="mt-1 block text-[11px] text-muted underline" onClick={() => showReference(ids, detail)}>
            Jump to it in the paper
          </button>
        </span>
      )}
    </>
  )
}

export function GeneratedBlock({ block, marks, onRemove }: { block: Block; marks?: TermMarks; onRemove?: () => void }) {
  const anchorProps = { 'data-block': true, 'data-srcs': [...new Set(block.sentences.flatMap((s) => s.src))].join(' '), 'data-anchor': block.sentences[0]?.src[0] }
  if (block.type === 'expansion') {
    return (
      <aside {...anchorProps} className="-mt-1 mb-4 border-l-2 border-line-soft py-0.5 pl-3 text-sm italic leading-relaxed text-muted">
        <span className="mr-1.5 not-italic label">{block.origin === 'user' ? '✦ AI-Explained' : '✦ AI'}</span>
        <GenSentences sentences={block.sentences} marks={marks} />
        <ShowOriginal sentences={block.sentences} />
        {onRemove && (
          <button type="button" className="ml-2 not-italic text-[11px] hover:text-fg" aria-label="Remove this explanation" onClick={onRemove}>
            ✕
          </button>
        )}
      </aside>
    )
  }
  if (block.type === 'key_points') {
    return (
      <ul {...anchorProps} className="mb-3 list-disc space-y-1 pl-6 leading-[1.75]">
        {block.sentences.map((s) => (
          <li key={s.id}>
            <GenSentences sentences={[s]} marks={marks} />
            <ShowOriginal sentences={[s]} />
          </li>
        ))}
      </ul>
    )
  }
  return (
    <p {...anchorProps} className="mb-3 leading-[1.75]">
      <GenSentences sentences={block.sentences} marks={marks} />
      <ShowOriginal sentences={block.sentences} />
    </p>
  )
}

/** Minimal GitHub-style pipe-table renderer for parser-extracted tables. */
export function MarkdownTable({ md }: { md: string }) {
  const rows = md
    .split('\n')
    .map((l) => l.trim())
    .filter((l) => l.startsWith('|'))
    .map((l) =>
      l
        .replace(/^\||\|$/g, '')
        .split('|')
        .map((c) => c.trim()),
    )
  if (rows.length === 0) return null
  const isSep = (r: string[]) => r.every((c) => /^:?-{2,}:?$/.test(c) || c === '')
  const header = rows[0]
  const body = rows.slice(1).filter((r) => !isSep(r))
  return (
    <div className="overflow-x-auto">
      <table className="mx-auto border-collapse text-xs">
        <thead>
          <tr>
            {header.map((c, i) => (
              <th key={i} className="border-b-2 border-line px-2 py-1 text-left font-bold">
                <MathText text={c} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {body.map((r, i) => (
            <tr key={i} className="border-b border-line-soft">
              {r.map((c, j) => (
                <td key={j} className="px-2 py-1 align-top">
                  <MathText text={c} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
