/** "New note" (Figma: quote, text, label chips, Ask AI / Cancel / Save). */
import { useState } from 'react'
import { NOTE_LABELS, useAddNote, type Anchor, type ReaderNoteLabel } from '../../lib/interactions'
import { toast } from '../../lib/toast'
import { ChipSelect } from '../ui/controls'
import { Modal } from '../ui/Modal'
import { MathText } from './MathText'
import { useReader } from './ReaderContext'
import { useSourceIndex } from './SourceIndex'

export function NotePopover({ anchor, onClose, onSaved }: { anchor: Anchor; onClose: () => void; onSaved: () => void }) {
  const reader = useReader()
  const idx = useSourceIndex()
  const add = useAddNote(reader.readingId)
  const [body, setBody] = useState('')
  const [label, setLabel] = useState<ReaderNoteLabel>('general')
  const where = anchor.figure_id ? (idx.figures.get(anchor.figure_id)?.label ?? 'Figure') : anchor.sentence_ids[0] ? idx.sentenceLabel(anchor.sentence_ids[0]).split(' · ')[0] : ''

  const save = () =>
    add.mutate(
      { anchor, label, body, origin: 'user' },
      {
        onSuccess: () => {
          toast('Note saved')
          onSaved()
        },
      },
    )

  return (
    <Modal title={`New note${where ? ` · ${where}` : ''}`} onClose={onClose}>
      <blockquote className="mb-3 border-l-2 border-line pl-3 text-sm italic text-muted">“<MathText text={anchor.quote} limit={300} />”</blockquote>
      <textarea
        className="input h-24"
        autoFocus
        placeholder="Your note (optional)"
        value={body}
        onChange={(e) => setBody(e.target.value)}
        aria-label="Note text"
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) save()
        }}
      />
      <p className="mb-1 mt-3 hint">Label</p>
      <ChipSelect label="Note label" options={[...NOTE_LABELS]} value={label} onChange={setLabel} />
      <div className="mt-4 flex justify-end gap-2">
        {reader.aiOn && (
          <button
            className="btn"
            onClick={() => {
              onClose()
              reader.openAsk(anchor)
            }}
          >
            Ask AI
          </button>
        )}
        <button className="btn" onClick={onClose}>
          Cancel
        </button>
        <button className="btn-primary" disabled={add.isPending} onClick={save}>
          Save
        </button>
      </div>
    </Modal>
  )
}
