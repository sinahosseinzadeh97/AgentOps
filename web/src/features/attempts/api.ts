import type { components } from '../../api-types'
import { request } from '../../shared/api'

type Schemas = components['schemas']
export type AttemptDetail = Schemas['AttemptDetail']
export type Trace = Schemas['TraceOut']
export type Step = Schemas['StepOut']
export type ArtifactContent = Schemas['ArtifactContent']
export type Explanation = Schemas['Explanation']
export type Check = Schemas['CheckOut']
export type PolicyResult = Schemas['PolicyResultOut']

const attemptPath = (id: string): string => `/attempts/${encodeURIComponent(id)}`
export const api = {
  attempt: (id: string): Promise<AttemptDetail> => request(attemptPath(id)),
  trace: (id: string, offset: number): Promise<Trace> => request(`${attemptPath(id)}/trace?limit=50&offset=${offset}`),
  artifact: (id: string, kind: string): Promise<ArtifactContent> => request(`${attemptPath(id)}/artifacts/${encodeURIComponent(kind)}`),
  checks: (id: string): Promise<Check[]> => request(`${attemptPath(id)}/checks`),
  explain: (id: string, metric: string): Promise<Explanation> => request(`${attemptPath(id)}/explain/${encodeURIComponent(metric)}`),
}
