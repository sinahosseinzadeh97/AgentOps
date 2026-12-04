import type { components } from '../../api-types'
import { request } from '../../shared/api'

export type Policies = components['schemas']['Page_PolicyOut_']
export type Policy = components['schemas']['PolicyOut']
export type GuardianPage = components['schemas']['Page_GuardianRow_']

export const api = {
  policies: (): Promise<Policies> => request('/policies?limit=100'),
  results: (id: string, violationsOnly: boolean): Promise<GuardianPage> => {
    const params = new URLSearchParams({ policy_version_id: id, limit: '100', offset: '0' })
    if (violationsOnly) params.set('violations_only', 'true')
    return request(`/guardian?${params}`)
  },
}
