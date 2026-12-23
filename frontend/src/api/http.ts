export class ApiError extends Error {
  /** `status` 0: the server was not reached. */
  constructor(message: string, readonly status: number) {
    super(message)
    this.name = 'ApiError'
  }
}

/** The session is missing or over. */
export class UnauthorizedError extends ApiError {
  constructor(message: string) {
    super(message, 401)
    this.name = 'UnauthorizedError'
  }
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  signal?: AbortSignal
  /** For sign-in and the session check: there a 401 is an answer for the caller. */
  signIn?: boolean
}

export interface HttpOptions {
  /** Relative, so the app works below any proxy path. */
  base?: string
  timeoutMs?: number
  /** The session, sent as a bearer token. */
  token?: () => string | null
  /** Called when an answer says that the session is over. */
  onSessionEnd?: () => void
}

/** Sends JSON or a form and turns every failure into an ApiError with a text for the user. */
export class HttpClient {
  constructor(private readonly options: HttpOptions = {}) {}

  async request<T>(path: string, { method = 'GET', body, signal, signIn = false }: RequestOptions = {}): Promise<T> {
    const { base = 'admin/', timeoutMs = method === 'GET' ? 30_000 : 120_000 } = this.options // a slot loads its model before it answers
    const timeout = AbortSignal.timeout(timeoutMs)
    const token = this.options.token?.() ?? null
    const form = body instanceof FormData
    let response: Response | undefined
    let text: string
    try {
      response = await fetch(base + path, {
        method,
        headers: { ...(token && { Authorization: `Bearer ${token}` }), ...(body !== undefined && !form && { 'Content-Type': 'application/json' }) },
        body: body === undefined || form ? body as FormData | undefined : JSON.stringify(body),
        signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
      })
      text = await response.text()
    } catch (error) {
      if (signal?.aborted) throw error
      throw new ApiError(timeout.aborted ? 'The server took too long to answer.' : 'The server could not be reached.', response?.status ?? 0)
    }
    // A late answer to an older session says nothing about this one.
    const current = token === (this.options.token?.() ?? null)
    return this.read(response, text, signIn, current)
  }

  private read<T>({ ok, status }: Response, text: string, signIn: boolean, current: boolean): T {
    let data: unknown
    let readable = true
    try {
      data = text ? JSON.parse(text) : undefined
    } catch {
      readable = false
    }
    if (ok && readable) return data as T
    const said = (data as { detail?: unknown } | null | undefined)?.detail
    if (status === 401 && !signIn) {
      if (current) this.options.onSessionEnd?.()
      throw new UnauthorizedError(typeof said === 'string' ? said : 'Sign in again.')
    }
    if (!readable) throw new ApiError(`The server sent an answer that could not be read (HTTP ${status}).`, status)
    throw new ApiError(typeof said === 'string' ? said : `The request failed (HTTP ${status}).`, status)
  }
}
