import { useState, type FormEvent } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { ThemeToggle } from '../components/ThemeToggle'
import { safeNext, useLogin, useMe, useSignup } from '../lib/auth'

/** One page for both /login and /signup (PLAN.md §5.0). Demo-grade: username + password only. */
export function AuthPage({ mode }: { mode: 'login' | 'signup' }) {
  const isSignup = mode === 'signup'
  const [params] = useSearchParams()
  const next = safeNext(params.get('next'))
  const navigate = useNavigate()
  const { data: me } = useMe()
  const login = useLogin()
  const signup = useSignup()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [localError, setLocalError] = useState<string | null>(null)

  const mutation = isSignup ? signup : login
  const error = localError ?? (mutation.error as Error | null)?.message ?? null

  if (me) return <Navigate to={me.onboarded ? next : '/welcome'} replace />

  function onSubmit(e: FormEvent) {
    e.preventDefault()
    setLocalError(null)
    if (isSignup && password !== confirm) {
      setLocalError("Passwords don't match.")
      return
    }
    mutation.mutate(
      { username, password },
      { onSuccess: (user) => navigate(isSignup || !user.onboarded ? '/welcome' : next, { replace: true }) },
    )
  }

  const switchHref = (isSignup ? '/login' : '/signup') + (params.get('next') ? `?next=${encodeURIComponent(next)}` : '')

  return (
    <div className="relative flex min-h-screen flex-col items-center justify-center px-4">
      <div className="absolute right-6 top-5">
        <ThemeToggle />
      </div>

      <h1 className="page-title mb-6">Papermaxxing</h1>

      <form onSubmit={onSubmit} className="pop box w-full max-w-sm space-y-4" noValidate>
        <div>
          <h2 className="section-title mb-0">{isSignup ? 'Create an account' : 'Log in'}</h2>
          <p className="hint">{isSignup ? 'Just a username and password. No email needed.' : 'Welcome back.'}</p>
        </div>

        <label className="block">
          <span className="mb-1 block font-bold">Username</span>
          <input
            className="input"
            autoComplete="username"
            autoFocus
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="e.g. alex"
            required
          />
          {isSignup && <span className="hint">3–32 characters: letters, numbers or _</span>}
        </label>

        <label className="block">
          <span className="mb-1 block font-bold">Password</span>
          <input
            className="input"
            type="password"
            autoComplete={isSignup ? 'new-password' : 'current-password'}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </label>

        {isSignup && (
          <label className="block">
            <span className="mb-1 block font-bold">Confirm password</span>
            <input
              className="input"
              type="password"
              autoComplete="new-password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              required
            />
          </label>
        )}

        {error && (
          <p role="alert" className="border border-danger px-3 py-2 text-danger">
            {error}
          </p>
        )}

        <button type="submit" className="btn-primary w-full" disabled={mutation.isPending || !username || !password}>
          {mutation.isPending ? 'Please wait…' : isSignup ? 'Create account' : 'Log in'}
        </button>

        <p className="text-center hint">
          {isSignup ? 'Already have an account? ' : 'New here? '}
          <Link to={switchHref} className="link text-fg">
            {isSignup ? 'Log in' : 'Create an account'}
          </Link>
        </p>
      </form>
    </div>
  )
}
