import { useSyncExternalStore } from 'react'
import { currentToast, subscribeToast } from '../../lib/toast'

export function ToastHost() {
  const msg = useSyncExternalStore(subscribeToast, currentToast)
  if (!msg) return null
  return (
    <div role="status" className="fixed bottom-6 left-1/2 z-50 -translate-x-1/2 bg-inverse-bg px-4 py-2 text-inverse-fg shadow-lg">
      {msg}
    </div>
  )
}
