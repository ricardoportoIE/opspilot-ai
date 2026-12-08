export async function api<T>(path: string, token = '', options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', `Bearer ${token}`)
  let response: Response
  try {
    response = await fetch(`/api/v1${path}`, { ...options, headers })
  } catch {
    throw new Error('The service is temporarily unavailable.')
  }
  if (response.status === 204) return undefined as T
  const body = await response.json().catch(() => undefined)
  if (!response.ok) throw new Error(body?.detail?.message ?? 'The service is temporarily unavailable.')
  return body
}

export function message(error: unknown): string {
  return error instanceof Error ? error.message : 'The service is temporarily unavailable.'
}
