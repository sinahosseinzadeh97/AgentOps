import type { components } from '../../api-types'
import { request } from '../../shared/api'

export type Onboarding = components['schemas']['OnboardingOut']
export type Step = components['schemas']['Step']

export const api = {
  onboarding: (): Promise<Onboarding> => request('/onboarding'),
}
