import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, api, unwrap, type User } from '../api/client'

export const ME_KEY = ['me'] as const

/** The logged-in user, or null when logged out. */
export function useMe() {
  return useQuery({
    queryKey: ME_KEY,
    queryFn: async (): Promise<User | null> => {
      try {
        return await unwrap(api.GET('/api/me'))
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null
        throw e
      }
    },
    staleTime: 5 * 60_000,
  })
}

type Creds = { username: string; password: string }

export function useLogin() {
  const qc = useQueryClient()
  return useMutation({
    meta: { inlineError: true },
    mutationFn: (body: Creds) => unwrap(api.POST('/api/auth/login', { body })),
    onSuccess: (user) => qc.setQueryData(ME_KEY, user),
  })
}

export function useSignup() {
  const qc = useQueryClient()
  return useMutation({
    meta: { inlineError: true },
    mutationFn: (body: Creds) => unwrap(api.POST('/api/auth/signup', { body })),
    onSuccess: (user) => qc.setQueryData(ME_KEY, user),
  })
}

export function useLogout() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => unwrap(api.POST('/api/auth/logout')),
    onSuccess: () => {
      qc.clear()
      qc.setQueryData(ME_KEY, null)
    },
  })
}

export function useMarkOnboarded() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => unwrap(api.POST('/api/me/onboarded')),
    onSuccess: (user) => qc.setQueryData(ME_KEY, user),
  })
}

/** Only allow same-site relative paths as redirect targets. */
export function safeNext(raw: string | null, fallback = '/'): string {
  return raw && raw.startsWith('/') && !raw.startsWith('//') ? raw : fallback
}
