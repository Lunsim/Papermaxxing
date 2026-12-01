import { useEffect, useState } from 'react'
import { isTypingTarget, SHORTCUTS } from '../lib/shortcuts'
import { Modal } from './ui/Modal'

/** Press ? anywhere to see the keyboard shortcuts. */
export function ShortcutsHelp() {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === '?' && !e.metaKey && !e.ctrlKey && !e.altKey && !isTypingTarget(e)) {
        e.preventDefault()
        setOpen((o) => !o)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])
  if (!open) return null
  return (
    <Modal title="Keyboard shortcuts" onClose={() => setOpen(false)}>
      <div className="space-y-4">
        {SHORTCUTS.map((g) => (
          <div key={g.group}>
            <p className="mb-1 font-bold">{g.group}</p>
            <table className="w-full text-sm">
              <tbody>
                {g.keys.map(([k, what]) => (
                  <tr key={k} className="border-b border-line-soft last:border-b-0">
                    <td className="w-16 py-1">
                      <kbd className="border border-line px-1.5 py-0.5 font-mono text-xs">{k}</kbd>
                    </td>
                    <td className="py-1">{what}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
      <p className="mt-4 hint">Shortcuts don't fire while you're typing in a box.</p>
    </Modal>
  )
}
