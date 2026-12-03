import type { components } from '../../api-types'
import { post, request } from '../../shared/api'

export type Spec = components['schemas']['SpecOut']
export type SpecControl = components['schemas']['SpecControl']

export const api = {
  specs: (): Promise<Spec[]> => request('/builder/specs'),
  build: (id: string): Promise<Spec> => request(`/builder/specs/${encodeURIComponent(id)}/build`, post()),
}
