export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message)
  }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  let response: Response
  try {
    response = await fetch(`/api/v1${path}`, { ...options, headers, credentials: 'same-origin' })
  } catch {
    throw new Error('The service is temporarily unavailable.')
  }
  if (response.status === 204) return undefined as T
  const body = await response.json().catch(() => undefined)
  if (!response.ok) throw new ApiError(response.status, body?.detail?.message ?? 'The service is temporarily unavailable.')
  return body
}

export function message(error: unknown): string {
  return error instanceof Error ? error.message : 'The service is temporarily unavailable.'
}
