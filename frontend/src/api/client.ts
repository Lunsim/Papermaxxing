/**
 * Typed API client. Types come from the backend's OpenAPI schema:
 *   npm run gen:api   (re-run after changing backend routes or schemas)
 */
import createClient from 'openapi-fetch'
import type { components, paths } from './schema'

export const api = createClient<paths>({ baseUrl: '', credentials: 'include' })

type S = components['schemas']
export type User = S['UserOut']
// Response shapes have every field present; request shapes ("-Input") may omit defaults.
export type Preferences = S['PreferencesOut']['data']
export type Paper = S['PaperOut']
export type Reading = S['ReadingOut']
export type Job = S['JobOut']
export type SourceDoc = S['SourceDoc']
export type Section = S['Section']
export type Paragraph = S['Paragraph']
export type Sentence = S['Sentence']
export type Figure = S['Figure']

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

/** Turn FastAPI's error body ({detail: string | [{msg}]}) into a readable message. */
function messageFrom(error: unknown, fallback: string): string {
  const detail = (error as { detail?: unknown } | undefined)?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg)
  return fallback
}

/** Unwrap an openapi-fetch result: return data or throw ApiError. */
export const OFFLINE_MESSAGE = "Can't reach the server. Check that the backend is running, then try again."

export async function unwrap<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let res
  try {
    res = await promise
  } catch {
    throw new ApiError(0, OFFLINE_MESSAGE) // network error: backend down or no connection
  }
  const { data, error, response } = res
  if (!response.ok) {
    const fallback = response.status >= 500 ? 'The server had a problem. Please try again.' : `Request failed (${response.status})`
    throw new ApiError(response.status, messageFrom(error, fallback))
  }
  return data as T
}
