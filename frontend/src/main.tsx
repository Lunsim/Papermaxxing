import { MutationCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, Navigate, RouterProvider } from 'react-router-dom'
import { Layout } from './components/Layout'
import { RequireAuth } from './components/RequireAuth'
import { ShortcutsHelp } from './components/ShortcutsHelp'
import { ErrorBoundary } from './components/ui/States'
import { ToastHost } from './components/ui/Toast'
import { toast } from './lib/toast'
import './index.css'
import { AddPaperPage } from './pages/AddPaperPage'
import { AuthPage } from './pages/AuthPage'
import { DevModelsPage } from './pages/DevModelsPage'
import { LibraryPage } from './pages/LibraryPage'
import { ReviewPage } from './pages/ReviewPage'
import { PreferencesPage } from './pages/PreferencesPage'
import { ReaderPage } from './pages/ReaderPage'
import { WelcomePage } from './pages/WelcomePage'

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
  // Any failed action tells the reader, unless the form already shows the error inline (meta.inlineError).
  mutationCache: new MutationCache({
    onError: (error, _vars, _ctx, mutation) => {
      if (!mutation.options.meta?.inlineError) toast((error as Error).message || 'That didn’t work. Please try again.', 5000)
    },
  }),
})

const router = createBrowserRouter([
  { path: '/login', element: <AuthPage mode="login" /> },
  { path: '/signup', element: <AuthPage mode="signup" /> },
  {
    path: '/welcome',
    element: (
      <RequireAuth>
        <WelcomePage />
      </RequireAuth>
    ),
  },
  {
    path: '/read/:readingId',
    element: (
      <RequireAuth>
        <ReaderPage />
      </RequireAuth>
    ),
  },
  {
    element: (
      <RequireAuth>
        <Layout />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <LibraryPage /> },
      { path: 'add', element: <AddPaperPage /> },
      { path: 'review', element: <ReviewPage /> },
      { path: 'preferences', element: <PreferencesPage /> },
      { path: 'dev/models', element: <DevModelsPage /> },
    ],
  },
  { path: '*', element: <Navigate to="/" replace /> },
])

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ErrorBoundary>
        <RouterProvider router={router} />
      </ErrorBoundary>
      <ShortcutsHelp />
      <ToastHost />
    </QueryClientProvider>
  </StrictMode>,
)
