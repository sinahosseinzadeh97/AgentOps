import type { components } from '../../api-types'
import { request } from '../../shared/api'

export type Overview = components['schemas']['Overview']
export type ExperimentMetrics = components['schemas']['ExperimentMetrics']
export type RunMetrics = components['schemas']['RunMetrics']
export type RateExplanation = components['schemas']['RateExplanation']

export const api = {
  overview: (): Promise<Overview> => request('/overview'),
  explain: (runId: string, metric: string): Promise<RateExplanation> =>
    request(`/runs/${encodeURIComponent(runId)}/explain/${encodeURIComponent(metric)}`),
}
