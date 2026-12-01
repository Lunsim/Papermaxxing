import { useEffect } from 'react'
import { Link, NavLink, Outlet } from 'react-router-dom'
import { usePrefs } from '../lib/prefs'
import { applySavedThemeIfUnset } from '../lib/theme'
import { ThemeToggle } from './ThemeToggle'
import { UserMenu } from './UserMenu'

const NAV = [
  { to: '/', label: 'Library', end: true },
  { to: '/review', label: 'Review', end: false },
  { to: '/preferences', label: 'My preferences', end: false },
]

/** Top nav from the Figma: logo left, links + theme + user menu right. */
export function Layout() {
  const { data: prefs } = usePrefs()
  // A new browser/device picks up the theme saved in your preferences.
  useEffect(() => {
    if (prefs) applySavedThemeIfUnset(prefs.data.display.theme)
  }, [prefs])
  return (
    <div className="min-h-screen">
      <header className="flex h-14 items-center gap-7 border-b-2 border-line px-8">
        <Link to="/" className="mr-auto text-lg font-bold">
          Papermaxxing
        </Link>
        <nav className="flex items-center gap-7">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              className={({ isActive }) => (isActive ? 'font-bold underline underline-offset-4' : 'hover:underline underline-offset-4')}
            >
              {n.label}
            </NavLink>
          ))}
        </nav>
        <ThemeToggle />
        <UserMenu />
      </header>
      <main className="mx-auto w-full max-w-[1040px] px-6 pb-12 pt-8">
        <Outlet />
      </main>
    </div>
  )
}
