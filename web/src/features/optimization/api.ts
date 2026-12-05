import type { components } from '../../api-types'
import { post, request } from '../../shared/api'
import type { Page } from '../../shared/api'

type Schemas = components['schemas']
export type Session = Schemas['SessionView']
export type SessionSummary = Schemas['SessionSummary']
export type SessionCreate = Schemas['SessionCreate']
export type Candidate = Schemas['CandidateView']
export type Decision = Schemas['DecisionRecord']
export type Holdout = Schemas['Holdout']
export type Limits = Schemas['Limits']
export type Bundle = Schemas['BundleDetail']
export type Agent = Schemas['AgentOut']
export type Dataset = Schemas['DatasetOut']

/** A step on one candidate. Every step answers with the whole session. */
export type Step =
  | { kind: 'approve'; candidate: string; by: string }
  | { kind: 'reject'; candidate: string; by: string; reason: string }
  | { kind: 'evaluate'; candidate: string }
  | { kind: 'decide'; candidate: string }
  | { kind: 'rollback'; candidate: string; by: string; reason: string }
  | { kind: 'propose'; content: string; note: string; by: string }

const sessions = '/optimization/sessions'
const candidates = '/optimization/candidates'
const id = encodeURIComponent

function step(session: string, action: Step): Promise<Session> {
  switch (action.kind) {
    case 'approve':
      return request(`${candidates}/${id(action.candidate)}/approve`, post({ by: action.by }))
    case 'reject':
      return request(`${candidates}/${id(action.candidate)}/reject`, post({ by: action.by, reason: action.reason }))
    case 'evaluate':
      return request(`${candidates}/${id(action.candidate)}/evaluate`, post())
    case 'decide':
      return request(`${candidates}/${id(action.candidate)}/decide`, post())
    case 'rollback':
      return request(`${sessions}/${id(session)}/rollback`, post({ to_candidate_id: action.candidate, by: action.by, reason: action.reason }))
    case 'propose':
      return request(`${sessions}/${id(session)}/candidates`, post({ content: action.content, note: action.note, proposed_by: action.by }))
  }
}

export const api = {
  sessions: (): Promise<Page<SessionSummary>> => request(`${sessions}?limit=100`),
  session: (session: string): Promise<Session> => request(`${sessions}/${id(session)}`),
  agents: (): Promise<Page<Agent>> => request('/agents?limit=100'),
  datasets: (): Promise<Page<Dataset>> => request('/datasets?limit=100'),
  bundle: (bundle: string): Promise<Bundle> => request(`/bundles/${id(bundle)}`),
  /** Record the baseline file, then open the session on it. */
  open: async (body: Omit<SessionCreate, 'baseline_bundle_id'>, bundleName: string, content: string): Promise<Session> => {
    const bundle = await request<Bundle>('/bundles', post({ name: bundleName, content }))
    return request(sessions, post({ ...body, baseline_bundle_id: bundle.id }))
  },
  step,
}

export const MAX_FILE_CHARACTERS = 65536 // the API refuses more; it counts bytes, which can only be stricter
export const plural = (count: number, word: string): string => `${count} ${word}${count === 1 ? '' : 's'}`
export const percent = (value: number): string => `${(value * 100).toFixed(1)}%`
export const pValue = (value: number): string => (value < 0.0001 ? value.toExponential(1) : value.toPrecision(3))
export const shortHash = (hash: string): string => hash.slice(0, 12)

/** A session still has trials running, so its view will change without anyone acting. */
export function isBusy(session: Session): boolean {
  return (
    session.limits.next_evaluation.code === 'session_busy' ||
    session.candidates.some((candidate) => candidate.development?.state === 'running' || candidate.holdout.status === 'running')
  )
}
