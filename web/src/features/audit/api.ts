import type { components } from '../../api-types'
import { request } from '../../shared/api'

export type AuditPage = components['schemas']['Page_AuditOut_']
export type AuditEntry = components['schemas']['AuditOut']

export const ACTIONS = ['override.recorded', 'consent.granted', 'consent.revoked', 'agent.registered']

export const api = {
  audit: (action: string): Promise<AuditPage> => {
    const params = new URLSearchParams({ limit: '100' })
    if (action) params.set('action', action)
    return request(`/audit?${params}`)
  },
}
