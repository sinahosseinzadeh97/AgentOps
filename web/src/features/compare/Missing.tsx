import type { ReactNode } from 'react'
import type { Estimate } from './api'
import { Unavailable } from '../../shared/ui'

export function Flag({ children }: { children: ReactNode }) {
  return <span className="rounded-sm border border-warn/50 px-1.5 font-mono text-[11px] text-warn">{children}</span>
}

/** A number the data cannot support, with the API's own reason: "not enough data: ..." or "unavailable: ...". */
export function Missing({ reason }: { reason: string | null | undefined }) {
  const text = reason ?? 'unavailable: not recorded'
  const cut = text.indexOf(': ')
  return (
    <p className="flex flex-wrap items-baseline gap-x-2">
      <Flag>{cut < 0 ? 'unavailable' : text.slice(0, cut)}</Flag>
      <span className="text-muted">{cut < 0 ? text : text.slice(cut + 2)}</span>
    </p>
  )
}

type IntervalTextProps = { estimate: Estimate; show: (value: number) => string }

/** An interval as text, or a dash carrying the reason there is none. */
export function IntervalText({ estimate, show }: IntervalTextProps) {
  if (estimate.low === null || estimate.low === undefined || estimate.high === null || estimate.high === undefined)
    return <Unavailable reason={estimate.reason ?? 'no interval'} />
  return <>{show(estimate.low)} to {show(estimate.high)}</>
}

/** The distinct reasons behind the dashes of a table, in words, so none of them hides in a tooltip. */
export function Reasons({ title, reasons }: { title?: string; reasons: (string | null | undefined)[] }) {
  const distinct = [...new Set(reasons.filter((reason): reason is string => Boolean(reason)))]
  if (distinct.length === 0) return null
  return (
    <ul className="mt-2 text-[12px] text-muted">
      {distinct.map((reason) => <li key={reason}>{title ? `${title}: ${reason}` : reason}</li>)}
    </ul>
  )
}
