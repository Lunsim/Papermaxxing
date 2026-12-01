import { useState } from 'react'
import { LEVEL_OPTIONS, labelOf } from '../../lib/prefs'
import { scoreFamiliarity, useFamiliarityCheck } from '../../lib/reading'
import { Modal } from '../ui/Modal'

type Level = 'new' | 'some' | 'expert'

/** ✦ Ask Me: 3 quick questions on prerequisites → suggested familiarity (PLAN.md §5.4). */
export function AskMeDialog({ paperId, onClose, onPick }: { paperId: number; onClose: () => void; onPick: (level: Level) => void }) {
  const { data, isPending, isError, error } = useFamiliarityCheck(paperId, true)
  const [answers, setAnswers] = useState<Record<number, number>>({})
  const [result, setResult] = useState<{ level: Level; correct: number } | null>(null)
  const qs = data?.questions ?? []
  const allAnswered = qs.length > 0 && qs.every((_, i) => answers[i] !== undefined)

  async function check() {
    const correct = qs.filter((q, i) => answers[i] === q.answer_index).length
    const { level } = await scoreFamiliarity(paperId, correct, qs.length)
    setResult({ level: level as Level, correct })
  }

  return (
    <Modal title="✦ Ask me: how well do I know this topic?" onClose={onClose}>
      {isPending && <p className="hint">Writing 3 quick questions about this paper's background…</p>}
      {isError && <p className="text-danger">{(error as Error).message}</p>}
      {qs.length > 0 && (
        <ol className="space-y-5">
          {qs.map((q, i) => (
            <li key={i}>
              <p className="mb-0.5 text-xs uppercase tracking-wide text-muted">{q.concept}</p>
              <p className="mb-2 font-bold">
                {i + 1}. {q.question}
              </p>
              <div className="space-y-1">
                {q.options.map((opt, j) => {
                  const picked = answers[i] === j
                  const reveal = result != null
                  const right = j === q.answer_index
                  return (
                    <label
                      key={j}
                      className={`flex cursor-pointer items-start gap-2 border px-3 py-1.5 ${
                        reveal && right ? 'border-line font-bold' : reveal && picked ? 'border-danger text-danger' : 'border-line-soft'
                      }`}
                    >
                      <input
                        type="radio"
                        name={`q${i}`}
                        disabled={reveal}
                        checked={picked}
                        onChange={() => setAnswers({ ...answers, [i]: j })}
                        className="mt-1 accent-[var(--fg)]"
                      />
                      <span>
                        {opt}
                        {reveal && right && ' ✓'}
                      </span>
                    </label>
                  )
                })}
              </div>
              {result && <p className="mt-1 hint">{q.explanation}</p>}
            </li>
          ))}
        </ol>
      )}

      {result ? (
        <div className="mt-5 border border-line bg-surface p-3">
          <p>
            You got <b>{result.correct}</b> of {qs.length}. Suggested level: <b>{labelOf(LEVEL_OPTIONS, result.level)}</b>.
          </p>
          <div className="mt-3 flex justify-end gap-2">
            <button className="btn" onClick={onClose}>
              Keep my choice
            </button>
            <button className="btn-primary" onClick={() => onPick(result.level)}>
              Use “{labelOf(LEVEL_OPTIONS, result.level)}”
            </button>
          </div>
        </div>
      ) : (
        qs.length > 0 && (
          <div className="mt-5 flex justify-end gap-2">
            <button className="btn" onClick={onClose}>
              Cancel
            </button>
            <button className="btn-primary" disabled={!allAnswered} onClick={check}>
              Check my answers
            </button>
          </div>
        )
      )}
    </Modal>
  )
}
