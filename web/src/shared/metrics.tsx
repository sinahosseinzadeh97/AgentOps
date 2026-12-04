import type { components } from '../api-types'
import { Score, Unavailable } from './ui'

export type MetricOut = components['schemas']['MetricOut']
export type MetricRateOut = components['schemas']['MetricRateOut']

export function RateCell({ rate }: { rate: MetricRateOut }) {
  const reasons = Object.keys(rate.reasons).join('; ') || 'nothing decided yet'
  if (rate.rate === null || rate.decided === 0) return <Unavailable reason={reasons} />
  return (
    <span className="font-mono">
      {rate.met}/{rate.decided} <span className="text-muted">{Math.round(rate.rate * 100)}%</span>
      {rate.unavailable > 0 && (
        <span className="ml-2 text-[11px] text-dim" title={reasons}>+{rate.unavailable} unavailable</span>
      )}
    </span>
  )
}

export function OutcomeValue({ metric }: { metric: MetricOut }) {
  if (metric.value === null) return <Unavailable reason={metric.reason ?? 'not recorded'} />
  return (
    <span className={metric.value ? 'text-ok' : 'text-bad'}>
      <Score value={metric.value ? 1 : 0} /> {metric.value ? 'met' : 'not met'}
    </span>
  )
}
