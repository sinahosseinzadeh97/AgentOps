// The typed client for the control plane. Types come from the API's own OpenAPI
// document (`make api-types`), so the page cannot drift from the backend's contract.
import type { components } from '../api-types'

type Schemas = components['schemas']
export type Page<T> = Omit<Schemas['Page_TaskOut_'], 'items'> & { items: T[] }

export const API_URL: string = import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8000'

export class ApiError extends Error {
  readonly code: string
  readonly status: number

  constructor(code: string, message: string, status: number) {
    super(message)
    this.code = code
    this.status = status
  }
}

// Every refusal from the API has the same envelope: { error: { code, message } }.
function describe(body: unknown, fallback: string): Schemas['ErrorDetail'] {
  if (typeof body === 'object' && body !== null && 'error' in body) {
    const error = body.error
    if (
      typeof error === 'object' &&
      error !== null &&
      'code' in error &&
      'message' in error &&
      typeof error.code === 'string' &&
      typeof error.message === 'string'
    ) {
      return { code: error.code, message: error.message }
    }
  }
  return { code: 'http_error', message: fallback }
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(API_URL + path, { ...init, headers: { 'Content-Type': 'application/json' } })
  } catch {
    throw new ApiError('unreachable', `The API at ${API_URL} is not answering. Start it with "make api".`, 0)
  }
}

export async function request<T>(path: string, init?: RequestInit, alsoAccept: number[] = []): Promise<T> {
  const response = await send(path, init)
  const body: T = await response.json().catch(() => null)
  if (!response.ok && !alsoAccept.includes(response.status)) {
    const { code, message } = describe(body, response.statusText)
    throw new ApiError(code, message, response.status)
  }
  return body
}

/** A response that is text, such as a Markdown export. A refusal still arrives in the JSON envelope. */
export async function requestText(path: string): Promise<string> {
  const response = await send(path)
  if (response.ok) return response.text()
  const { code, message } = describe(await response.json().catch(() => null), response.statusText)
  throw new ApiError(code, message, response.status)
}

export const post = (body?: unknown): RequestInit => ({
  method: 'POST',
  body: body === undefined ? undefined : JSON.stringify(body),
})

// Readiness has no schema in OpenAPI. Validate its checks and expose display entries.
export async function readiness(): Promise<[string, boolean][]> {
  const body = await request<unknown>('/ready', undefined, [503])
  if (
    typeof body !== 'object' ||
    body === null ||
    !('checks' in body) ||
    typeof body.checks !== 'object' ||
    body.checks === null
  ) {
    throw new Error('The API returned no readiness checks.')
  }
  return Object.entries(body.checks).map(([name, value]) => {
    if (typeof value !== 'boolean') throw new Error(`The API returned an invalid readiness check: ${name}.`)
    return [name, value]
  })
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong.'
}
