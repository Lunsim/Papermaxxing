/** Shared loading / empty / error states, so every page says clearly what's going on. */
import { Component, type ErrorInfo, type ReactNode } from 'react'

export function LoadingState({ label = 'Loading…' }: { label?: string }) {
  return (
    <p className="hint" role="status" aria-live="polite">
      {label}
    </p>
  )
}

export function ErrorState({ title = 'Something went wrong', error, onRetry, children }: { title?: string; error?: unknown; onRetry?: () => void; children?: ReactNode }) {
  const msg = error instanceof Error ? error.message : typeof error === 'string' ? error : null
  return (
    <div role="alert" className="border border-danger px-5 py-4">
      <p className="font-bold text-danger">{title}</p>
      {msg && <p className="mt-1 text-sm">{msg}</p>}
      {children && <div className="mt-1 text-sm">{children}</div>}
      {onRetry && (
        <button className="btn btn-sm mt-3" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  )
}

export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 border border-dashed border-line px-6 py-12 text-center">
      <p className="font-bold">{title}</p>
      {children && <div className="max-w-md text-sm text-muted">{children}</div>}
      {action}
    </div>
  )
}

/** Last-resort net for unexpected rendering errors: a friendly page instead of a blank screen. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Unexpected error', error, info.componentStack)
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className="mx-auto max-w-lg px-6 py-20">
        <ErrorState title="This page hit an unexpected problem" error={this.state.error}>
          Your notes and progress are saved on the server. Reloading usually fixes it.
        </ErrorState>
        <div className="mt-4 flex gap-2">
          <button className="btn-primary" onClick={() => window.location.reload()}>
            Reload the page
          </button>
          <a className="btn" href="/">
            Go to the library
          </a>
        </div>
      </div>
    )
  }
}
