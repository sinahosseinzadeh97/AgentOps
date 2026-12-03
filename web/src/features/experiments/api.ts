import type { components } from '../../api-types'
import { post, request } from '../../shared/api'
import type { Page } from '../../shared/api'

type Schemas = components['schemas']
export type Experiment = Schemas['ExperimentOut']
export type ExperimentSummary = Schemas['ExperimentSummary']
export type Run = Schemas['RunOut']
export type Attempt = Schemas['AttemptOut']
export type Dataset = Schemas['DatasetOut']
export type Agent = Schemas['AgentOut']
export type ExperimentCreate = Schemas['ExperimentCreate']

export const api = {
  experiments: (): Promise<Page<ExperimentSummary>> => request('/experiments?limit=100'),
  experiment: (id: string): Promise<Experiment> => request(`/experiments/${encodeURIComponent(id)}`),
  agents: (): Promise<Page<Agent>> => request('/agents?limit=100'),
  createExperiment: (body: ExperimentCreate): Promise<Experiment> => request('/experiments', post(body)),
  startExperiment: (id: string): Promise<Experiment> => request(`/experiments/${encodeURIComponent(id)}/start`, post()),
  cancelExperiment: (id: string): Promise<Experiment> =>
    request(`/experiments/${encodeURIComponent(id)}/cancel`, post()),
}
