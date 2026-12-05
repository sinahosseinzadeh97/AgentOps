import type { components } from '../api-types'
import { Flag, Score, Unavailable } from './ui'

export type MetricOut = components['schemas']['MetricOut']
export type MetricRateOut = components['schemas']['MetricRateOut']

const JUDGED: Record<string, string> = { simulated: 'simulated judge', model: 'model judge', human: 'human override' }

/** Where a judged outcome's scores came from. With "simulated judge" on it, no real judge ruled. */
export function JudgedBy({ sources }: { sources: string[] }) {
  if (sources.length === 0) return null
  return (
    <span className="ml-2 inline-flex gap-1">
      {sources.map((source) => <Flag key={source}>{JUDGED[source] ?? source}</Flag>)}
    </span>
  )
}

export function RateCell({ rate }: { rate: MetricRateOut }) {
  const reasons = Object.keys(rate.reasons).join('; ') || 'nothing decided yet'
  if (rate.rate === null || rate.decided === 0) return <><Unavailable reason={reasons} /><JudgedBy sources={rate.judged_by} /></>
  return (
    <span className="font-mono">
      {rate.met}/{rate.decided} <span className="text-muted">{Math.round(rate.rate * 100)}%</span>
      {rate.unavailable > 0 && (
        <span className="ml-2 text-[11px] text-dim" title={`${reasons}. Had none of them met it, the rate would be ${Math.round((rate.floor ?? 0) * 100)}%.`}>
          +{rate.unavailable} unavailable, at least {Math.round((rate.floor ?? 0) * 100)}%
        </span>
      )}
      <JudgedBy sources={rate.judged_by} />
    </span>
  )
}

export function OutcomeValue({ metric }: { metric: MetricOut }) {
  if (metric.value === null) return <Unavailable reason={metric.reason ?? 'not recorded'} />
  return (
    <span className={metric.value ? 'text-ok' : 'text-bad'}>
      <Score value={metric.value ? 1 : 0} /> {metric.value ? 'met' : 'not met'}
      <JudgedBy sources={metric.judged_by} />
    </span>
  )
}
