import type { components } from '../../api-types'
import { request, requestText } from '../../shared/api'
import type { Page } from '../../shared/api'

type Schemas = components['schemas']
export type Report = Schemas['Report']
export type RunSummary = Schemas['RunSummary']
export type Comparison = Schemas['Comparison']
export type Estimate = Schemas['Estimate']
export type Significance = Schemas['Significance']
export type Front = Schemas['Front']
export type RunRow = Schemas['RunRow']

export const MAX_RUNS = 6 // the API refuses more in one report

function query(runs: string[], metric: string): string {
  const params = new URLSearchParams({ metric })
  for (const run of runs) params.append('run', run)
  return params.toString()
}

export const api = {
  runs: (): Promise<Page<RunRow>> => request('/runs?limit=200'),
  compare: (runs: string[], metric: string): Promise<Report> => request(`/compare?${query(runs, metric)}`),
  markdown: (runs: string[], metric: string): Promise<string> => requestText(`/compare/markdown?${query(runs, metric)}`),
}

export const percent = (value: number): string => `${(value * 100).toFixed(1)}%`
export const size = (value: number): string => `${(value * 100).toFixed(1)} points`
export const points = (value: number): string => `${value > 0 ? '+' : ''}${size(value)}`
export const pValue = (value: number): string => (value < 0.0001 ? value.toExponential(1) : value.toPrecision(3))
export const shortHash = (hash: string | null): string => hash?.slice(0, 12) ?? 'none'
export const plural = (count: number, word: string): string => `${count} ${word}${count === 1 ? '' : 's'}`

/** Save text the page already holds as a file. */
export function saveFile(name: string, text: string, type: string): void {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
}
