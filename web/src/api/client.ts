// Reads are scoped by the caller. Never retry a mutation or cache a response here.
export class ApiError extends Error {
  readonly status: number
  readonly code?: string
  readonly reasonCode?: string

  constructor(status: number, code: string | undefined, message: string, reasonCode?: string) {
    super(message)
    this.status = status
    this.code = code
    this.reasonCode = reasonCode
  }
}

export function managementFetch(path: string, init?: RequestInit) {
  return fetch(path, { ...init, credentials: 'same-origin', cache: 'no-store' })
}

export function jsonPost(body: object, key?: string, headers?: Record<string, string>): RequestInit {
  return {
    method: 'POST', body: JSON.stringify(body),
    headers: { 'Content-Type': 'application/json', ...headers, ...(key && { 'Idempotency-Key': key }) },
  }
}

type Options = RequestInit & {
  errorType?: typeof ApiError
  networkError?: string
  invalidResponse?: string
}

function nonempty(value: unknown) {
  return typeof value === 'string' && value.trim() ? value : undefined
}

// HTTP failures retain FastAPI's structured detail. Abort, network, and invalid
// JSON on success stay distinct so a caller can decide whether a retry is safe.
export async function requestJson<T>(path: string, fallback: string, options: Options = {}): Promise<T> {
  const { errorType: Failure = ApiError, networkError, invalidResponse, ...init } = options
  const response = await managementFetch(path, init).catch((error) => {
    if (init.signal?.aborted || !networkError) throw error
    throw new Error(networkError)
  })
  const data = await response.json().catch((error) => {
    if (init.signal?.aborted) throw error
    if (response.ok) throw new Error(invalidResponse ?? fallback)
    return undefined
  })
  if (!response.ok) {
    const detail = data?.detail
    const code = nonempty(detail?.code)
    const validation = Array.isArray(detail)
      ? detail.map((item) => nonempty(item?.msg)).filter(Boolean).join(' · ') : ''
    const message = nonempty(detail) ?? nonempty(detail?.message) ?? nonempty(validation) ?? fallback
    throw new Failure(response.status, code, message, nonempty(detail?.reason_code))
  }
  if (data == null && invalidResponse) throw new Error(invalidResponse)
  return data as T
}
