// A value on a fixed scale, with its interval when it has one. The numbers are always printed beside the mark.

type IntervalMarkProps = {
  value: number
  low?: number | null
  high?: number | null
  min: number
  max: number
  /** Read out and shown on hover: the value, its interval and what they rest on. */
  label: string
  /** A point on the scale worth a tick, such as zero for a difference. */
  reference?: number
}

/** A filled dot is a value with its interval. A hollow dot is a value the data gives no interval for. */
export function IntervalMark({ value, low, high, min, max, label, reference }: IntervalMarkProps) {
  const at = (point: number): string => `${((Math.min(max, Math.max(min, point)) - min) / (max - min)) * 100}%`
  const hasInterval = low !== null && low !== undefined && high !== null && high !== undefined
  return (
    <svg role="img" aria-label={label} className="block h-4 w-full min-w-40 overflow-visible">
      <title>{label}</title>
      <line x1="0" x2="100%" y1="50%" y2="50%" className="stroke-line" strokeWidth="1" />
      {reference !== undefined && (
        <line x1={at(reference)} x2={at(reference)} y1="0" y2="100%" className="stroke-dim" strokeWidth="1" />
      )}
      {hasInterval && (
        <line x1={at(low)} x2={at(high)} y1="50%" y2="50%" className="stroke-muted" strokeWidth="2" strokeLinecap="round" />
      )}
      <circle
        cx={at(value)}
        cy="50%"
        r="4"
        className={hasInterval ? 'fill-ink stroke-canvas' : 'fill-canvas stroke-ink'}
        strokeWidth={hasInterval ? 2 : 1.5}
      />
    </svg>
  )
}

export function IntervalLegend() {
  return (
    <p className="text-[12px] text-dim">
      <span aria-hidden="true">●</span> a value with its interval · <span aria-hidden="true">○</span> a value the data
      gives no interval for
    </p>
  )
}
