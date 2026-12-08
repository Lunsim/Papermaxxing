import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useLogout, useMe } from '../lib/auth'
import { useAiStatus } from '../lib/papers'

export function UserMenu() {
  const { data: user } = useMe()
  const logout = useLogout()
  const { data: ai } = useAiStatus()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !ref.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', close)
    }
  }, [open])

  if (!user) return null

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="menu"
        className="px-2 py-1 hover:bg-surface"
      >
        {user.display_name || user.username} ▾
      </button>
      {open && (
        <div role="menu" className="pop absolute right-0 top-full z-20 mt-1 w-44">
          <Link role="menuitem" to="/preferences" onClick={() => setOpen(false)} className="block px-3 py-2 hover:bg-surface">
            My preferences
          </Link>
          {ai?.dev_mode && (
            <Link role="menuitem" to="/dev/models" onClick={() => setOpen(false)} className="block px-3 py-2 text-muted hover:bg-surface">
              Developer: models
            </Link>
          )}
          <button
            role="menuitem"
            className="block w-full px-3 py-2 text-left hover:bg-surface"
            onClick={() => logout.mutate(undefined, { onSuccess: () => navigate('/login') })}
          >
            Log out
          </button>
        </div>
      )}
    </div>
  )
}
