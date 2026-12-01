import type { ReactNode } from 'react'
import { ErrorState, LoadingState } from './ui/States'
import { Navigate, useLocation } from 'react-router-dom'
import { useMe } from '../lib/auth'

/** Route guard: logged-out users go to /login?next=<where they were going>. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { data: user, isPending, isError, error, refetch } = useMe()
  const location = useLocation()

  if (isPending) return <div className="p-8"><LoadingState /></div>
  if (isError)
    return (
      <div className="mx-auto max-w-lg px-6 py-20">
        <ErrorState title="Can't reach Papermaxxing" error={error} onRetry={() => refetch()} />
      </div>
    )
  if (!user) {
    const next = encodeURIComponent(location.pathname + location.search)
    return <Navigate to={`/login?next=${next}`} replace />
  }
  return <>{children}</>
}
