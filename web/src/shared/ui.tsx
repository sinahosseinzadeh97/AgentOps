// Small presentational pieces shared by the pages.
import type { ButtonHTMLAttributes, ReactNode } from 'react'

const STATE_TONE: Record<string, string> = {
  draft: 'border-line text-muted',
  pending: 'border-line text-muted',
  running: 'border-warn/50 text-warn',
  complete: 'border-ok/50 text-ok',
  finished: 'border-ok/50 text-ok',
  frozen: 'border-line text-ink',
  partial: 'border-warn/50 text-warn',
  infra_failed: 'border-bad/50 text-bad',
  cancelled: 'border-line text-dim',
  'spec error': 'border-bad/50 text-bad',
  'not built': 'border-line text-muted',
  built: 'border-ok/50 text-ok',
  proposed: 'border-line text-muted',
  approved: 'border-line text-ink',
  evaluating: 'border-warn/50 text-warn',
  accepted: 'border-ok/50 text-ok',
  rejected: 'border-bad/50 text-bad',
  inconclusive: 'border-warn/50 text-warn',
  rolled_back: 'border-line text-dim',
  sealed: 'border-line text-dim',
  not_run: 'border-warn/50 text-warn',
  available: 'border-ok/50 text-ok',
}

type StateBadgeProps = { state: string }

export function StateBadge({ state }: StateBadgeProps) {
  const tone = STATE_TONE[state] ?? 'border-line text-muted'
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-sm border px-1.5 font-mono text-[11px] ${tone}`}>
      {state === 'running' && (
        <span className="size-1.5 rounded-full bg-warn motion-safe:animate-pulse" aria-hidden="true" />
      )}
      {state.replace('_', ' ')}
    </span>
  )
}

/** A short label that marks a value as needing care: a rule that refused, a caveat, a count of looks. */
export function Flag({ children }: { children: ReactNode }) {
  return <span className="rounded-sm border border-warn/50 px-1.5 font-mono text-[11px] text-warn">{children}</span>
}

type UnavailableProps = { reason: string }

/** A value that was never recorded. Shown as a dash, never as zero. */
export function Unavailable({ reason }: UnavailableProps) {
  return (
    <span className="text-dim" title={reason}>
      —<span className="sr-only">{reason}</span>
    </span>
  )
}

type ScoreProps = { value: number | null | undefined }

export function Score({ value }: ScoreProps) {
  if (value === null || value === undefined) {
    return <Unavailable reason="not recorded" />
  }
  if (value === 1) {
    return (
      <span className="text-ok" title="1.0">
        ✓<span className="sr-only">pass</span>
      </span>
    )
  }
  if (value === 0) {
    return (
      <span className="text-bad" title="0.0">
        ✗<span className="sr-only">fail</span>
      </span>
    )
  }
  return <span className="text-warn">{value.toFixed(2)}</span>
}

type VerdictProps = { value: boolean | null }

/** A checker's verdict on a task: passed, failed, or never run. Not a score, so it does not borrow one's label. */
export function Verdict({ value }: VerdictProps) {
  if (value === null) return <Unavailable reason="not validated yet" />
  return (
    <span className={value ? 'text-ok' : 'text-bad'} title={value ? 'passed' : 'failed'}>
      {value ? '✓' : '✗'}
      <span className="sr-only">{value ? 'passed' : 'failed'}</span>
    </span>
  )
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'quiet' | 'danger'
  children: ReactNode
}

const BUTTON_TONE: Record<NonNullable<ButtonProps['variant']>, string> = {
  primary: 'bg-accent text-canvas hover:brightness-110 active:brightness-95',
  quiet: 'border border-line text-ink hover:bg-raised active:bg-panel',
  danger: 'border border-bad/50 text-bad hover:bg-bad/10 active:bg-bad/20',
}

export function Button({ variant = 'quiet', className = '', children, ...rest }: ButtonProps) {
  return (
    <button
      type="button"
      className={`rounded-sm px-3 py-1.5 text-[13px] font-medium transition-[filter,background-color] duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${BUTTON_TONE[variant]} ${className}`}
      {...rest}
    >
      {children}
    </button>
  )
}

type NoticeProps = { tone?: 'info' | 'error'; children: ReactNode }

export function Notice({ tone = 'info', children }: NoticeProps) {
  const style = tone === 'error' ? 'border-bad/50 text-bad' : 'border-line text-muted'
  return (
    <p role={tone === 'error' ? 'alert' : 'note'} className={`border-l-2 py-1 pl-3 ${style}`}>
      {children}
    </p>
  )
}
