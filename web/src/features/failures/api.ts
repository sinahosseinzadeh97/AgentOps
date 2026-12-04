import type { components } from '../../api-types'
import { request } from '../../shared/api'

export type FailureSummary = components['schemas']['FailureSummary']
export type FailurePage = components['schemas']['Page_FailureRow_']

export const api = {
  summary: (): Promise<FailureSummary> => request('/failures/summary'),
  failures: (label: string | null): Promise<FailurePage> => {
    const params = new URLSearchParams({ limit: '100', offset: '0' })
    if (label !== null) params.set('label', label)
    return request(`/failures?${params}`)
  },
}
