/**
 * Light / Dark / System theme (PLAN.md §5.1).
 * Saved in localStorage; index.html applies it before first paint.
 * (Syncing with user_prefs.display.theme comes with the Preferences page in M2.)
 */
import { useEffect, useSyncExternalStore } from 'react'

export type ThemePref = 'light' | 'dark' | 'system'

const KEY = 'pm-theme'
const media = window.matchMedia('(prefers-color-scheme: dark)')
const listeners = new Set<() => void>()

function read(): ThemePref {
  const v = localStorage.getItem(KEY)
  return v === 'light' || v === 'dark' ? v : 'system'
}

function apply(pref: ThemePref) {
  const dark = pref === 'dark' || (pref === 'system' && media.matches)
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
}

export function setTheme(pref: ThemePref) {
  localStorage.setItem(KEY, pref)
  apply(pref)
  listeners.forEach((l) => l())
}

function subscribe(cb: () => void) {
  listeners.add(cb)
  return () => listeners.delete(cb)
}

export function useTheme(): [ThemePref, (p: ThemePref) => void] {
  const pref = useSyncExternalStore(subscribe, read)

  // Follow OS changes while on "system".
  useEffect(() => {
    const onChange = () => read() === 'system' && apply('system')
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [])

  return [pref, setTheme]
}

/** Use the theme from the user's saved preferences unless this browser already has a choice. */
export function applySavedThemeIfUnset(pref: ThemePref) {
  if (!localStorage.getItem(KEY)) setTheme(pref)
}
