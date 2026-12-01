let message: string | null = null
let timer: number | undefined
const listeners = new Set<() => void>()

/** Show a short message at the bottom of the screen. */
export function toast(msg: string, ms = 2600) {
  message = msg
  listeners.forEach((l) => l())
  window.clearTimeout(timer)
  timer = window.setTimeout(() => {
    message = null
    listeners.forEach((l) => l())
  }, ms)
}

export function subscribeToast(cb: () => void) {
  listeners.add(cb)
  return () => {
    listeners.delete(cb)
  }
}

export function currentToast() {
  return message
}
