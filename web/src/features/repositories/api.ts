import type { components } from '../../api-types'
import { post, request } from '../../shared/api'
import type { Page } from '../../shared/api'

type Schemas = components['schemas']
export type Repository = Schemas['RepositoryOut']
export type RepositorySummary = Schemas['RepositorySummary']
export type RepositoryImport = Schemas['RepositoryImport']
export type Profile = Schemas['ProfileOut']
export type Evidence = Schemas['Evidence']
export type Command = Schemas['Command']
export type FixCandidate = Schemas['FixCandidate']

export const api = {
  repositories: (): Promise<Page<RepositorySummary>> => request('/repositories?limit=100'),
  repository: (id: string): Promise<Repository> => request(`/repositories/${encodeURIComponent(id)}`),
  importRepository: (body: RepositoryImport): Promise<Repository> => request('/repositories', post(body)),
}
