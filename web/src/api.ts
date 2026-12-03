// The typed client for the control plane. Types come from the API's own OpenAPI
// document (`make api-types`), so the page cannot drift from the backend's contract.
import type { components } from './api-types'

type Schemas = components['schemas']
export type Experiment = Schemas['ExperimentOut']
export type ExperimentSummary = Schemas['ExperimentSummary']
export type Run = Schemas['RunOut']
export type Attempt = Schemas['AttemptOut']
export type Dataset = Schemas['DatasetOut']
export type Agent = Schemas['AgentOut']
export type ExperimentCreate = Schemas['ExperimentCreate']

export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface Readiness {
  ready: boolean
  checks: Record<string, boolean>
}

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

interface ErrorBody {
  error?: { code?: string; message?: string }
}

// Every refusal from the API has the same envelope: { error: { code, message } }.
function describe(body: unknown, fallback: string): { code: string; message: string } {
  const { error } = (typeof body === 'object' && body !== null ? body : {}) as ErrorBody
  return { code: error?.code ?? 'http_error', message: error?.message ?? fallback }
}

async function request<T>(path: string, init?: RequestInit, alsoAccept: number[] = []): Promise<T> {
  let response: Response
  try {
    response = await fetch(API_URL + path, { ...init, headers: { 'Content-Type': 'application/json' } })
  } catch {
    throw new ApiError('unreachable', `The API at ${API_URL} is not answering. Start it with "make api".`, 0)
  }
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok && !alsoAccept.includes(response.status)) {
    const { code, message } = describe(body, response.statusText)
    throw new ApiError(code, message, response.status)
  }
  return body as T
}

const post = (body?: unknown): RequestInit => ({
  method: 'POST',
  body: body === undefined ? undefined : JSON.stringify(body),
})

export const api = {
  ready: (): Promise<Readiness> => request('/ready', undefined, [503]),
  experiments: (): Promise<Page<ExperimentSummary>> => request('/experiments?limit=100'),
  experiment: (id: string): Promise<Experiment> => request(`/experiments/${encodeURIComponent(id)}`),
  datasets: (): Promise<Page<Dataset>> => request('/datasets?limit=100'),
  agents: (): Promise<Page<Agent>> => request('/agents?limit=100'),
  createExperiment: (body: ExperimentCreate): Promise<Experiment> => request('/experiments', post(body)),
  startExperiment: (id: string): Promise<Experiment> => request(`/experiments/${encodeURIComponent(id)}/start`, post()),
  cancelExperiment: (id: string): Promise<Experiment> =>
    request(`/experiments/${encodeURIComponent(id)}/cancel`, post()),
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong.'
}
