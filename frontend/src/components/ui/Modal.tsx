import { useEffect, useRef, type ReactNode } from 'react'

/** Wireframe dialog (Figma "Settings for this paper" style). Esc / backdrop click closes. */
export function Modal({ title, onClose, children, width = 'max-w-lg' }: { title: string; onClose: () => void; children: ReactNode; width?: string }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    ref.current?.focus()
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-40 flex items-start justify-center overflow-y-auto bg-bg/70 p-6 pt-16" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title} className={`pop w-full ${width} outline-none`}>
        <div className="flex items-center border-b border-line px-5 py-3">
          <b className="flex-1">{title}</b>
          <button onClick={onClose} aria-label="Close" className="px-1 hover:opacity-60">
            ✕
          </button>
        </div>
        <div className="p-5">{children}</div>
      </div>
    </div>
  )
}
