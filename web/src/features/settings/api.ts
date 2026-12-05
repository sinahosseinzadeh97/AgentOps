import type { components } from '../../api-types'
import { post, request } from '../../shared/api'

type Schemas = components['schemas']
export type Settings = Schemas['SettingsOut']
export type Consent = Schemas['ConsentOut']
export type ConsentCreate = Schemas['ConsentCreate']

export const api = {
  settings: (): Promise<Settings> => request('/settings'),
  consents: (): Promise<Consent[]> => request('/consents'),
  grant: (body: ConsentCreate): Promise<Consent> => request('/consents', post(body)),
  revoke: (id: string, by: string): Promise<Consent> =>
    request(`/consents/${encodeURIComponent(id)}/revoke`, post({ revoked_by: by })),
}
