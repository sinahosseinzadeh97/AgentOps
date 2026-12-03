import type { components } from '../../api-types'
import { post, request } from '../../shared/api'
import type { Page } from '../../shared/api'

type Schemas = components['schemas']
export type Dataset = Schemas['DatasetOut']
export type DatasetDetailData = Schemas['DatasetDetail']
export type DatasetCreate = Schemas['DatasetCreate']
export type DatasetTask = Schemas['DatasetTask']
export type Task = Schemas['TaskOut']

export const api = {
  datasets: (): Promise<Page<Dataset>> => request('/datasets?limit=100'),
  dataset: (id: string): Promise<DatasetDetailData> => request(`/datasets/${encodeURIComponent(id)}`),
  tasks: (): Promise<Page<Task>> => request('/tasks?limit=200'),
  createDataset: (body: DatasetCreate): Promise<DatasetDetailData> => request('/datasets', post(body)),
  freezeDataset: (id: string): Promise<DatasetDetailData> =>
    request(`/datasets/${encodeURIComponent(id)}/freeze`, post()),
}
