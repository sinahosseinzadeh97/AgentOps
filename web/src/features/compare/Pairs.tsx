import type { ReactNode } from 'react'
import type { Comparison, Report, Significance } from './api'
import { pValue, percent, plural, points, size } from './api'
import { Flag, Missing } from './Missing'
import { IntervalMark } from '../../shared/intervals'
import { Section } from '../../shared/layout'

const COUNT_NAMES: Record<string, string> = {
  both: 'both met',
  only_a: 'only A',
  only_b: 'only B',
  neither: 'neither',
  strata: 'tasks as strata',
  mantel_fleiss: 'Mantel-Fleiss criterion',
  differing: 'tasks that differ',
  assignments: 'sign assignments counted',
  resamples: 'sign assignments drawn',
}

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[13rem_minmax(0,1fr)] gap-x-6 border-t border-line py-2">
      <dt className="text-muted">{term}</dt>
      <dd className="flex flex-col gap-1">{children}</dd>
    </div>
  )
}

type PairProps = { each: Comparison; labels: Record<string, string>; report: Report }

function Difference({ each, level }: { each: Comparison; level: string }) {
  const difference = each.difference
  if (difference.value === null) return <Missing reason={difference.reason} />
  const hasInterval = typeof difference.low === 'number' && typeof difference.high === 'number'
  const interval = hasInterval ? `${level} interval ${points(difference.low ?? 0)} to ${points(difference.high ?? 0)}` : 'no interval'
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-1">
        <span className="font-mono">{points(difference.value)}</span>
        <span className="w-64 px-1">
          <IntervalMark value={difference.value} low={difference.low} high={difference.high} min={-1} max={1} reference={0}
            label={`A minus B: ${points(difference.value)}, ${interval}, over ${plural(difference.n, 'task')}`} />
        </span>
        {hasInterval && <span className="font-mono text-muted">{interval}</span>}
      </div>
      {!hasInterval && <Missing reason={difference.reason} />}
      {difference.note && <p className="flex flex-wrap items-baseline gap-x-2"><Flag>narrow interval</Flag><span className="text-muted">{difference.note}</span></p>}
      {each.rate_a !== null && each.rate_b !== null && (
        <p className="font-mono text-[12px] text-muted">
          on these tasks A {percent(each.rate_a)} · B {percent(each.rate_b)}
        </p>
      )}
    </>
  )
}

type TestProps = { test: Significance; holm: number | null; bonferroni: number | null; report: Report }

/** One test of a pair: its method, its p-value with the corrections, and what it asks. */
function Test({ test, holm, bonferroni, report }: TestProps) {
  const counts = Object.entries(test.detail ?? {}).map(([name, value]) => `${COUNT_NAMES[name] ?? name} ${Number(value.toFixed(2))}`)
  return (
    <>
      <p>{test.method}</p>
      {typeof test.p_value !== 'number' ? <Missing reason={test.reason} /> : (
        <p className="font-mono">
          p = {pValue(test.p_value)}
          {holm !== null && bonferroni !== null && (
            <span className="text-muted">
              {' '}· Holm {pValue(holm)} · Bonferroni {pValue(bonferroni)} over the {plural(report.family, 'comparison')} of this report
            </span>
          )}
        </p>
      )}
      {holm !== null && (
        <p className="text-muted">
          {holm < report.alpha ? 'Below' : 'Not below'} {report.alpha} after Holm's correction
          {holm < report.alpha ? '.' : ': not a finding that the two are equal.'}
        </p>
      )}
      {test.note && (
        <p className="flex flex-wrap items-baseline gap-x-2">
          <Flag>{test.underpowered ? 'underpowered' : 'what this test asks'}</Flag>
          <span className="text-muted">{test.note}</span>
        </p>
      )}
      {counts.length > 0 && <p className="font-mono text-[12px] text-muted">{counts.join(' · ')}</p>}
    </>
  )
}

function Pair({ each, labels, report }: PairProps) {
  const effect = each.minimum_detectable_effect
  const title = `${labels[each.a]} against ${labels[each.b]}`
  const leftOut = Object.entries(each.left_out_reasons).map(([reason, count]) => `${count} × ${reason}`).join('; ')
  return (
    <section aria-label={title}>
      <h3 className="mb-2 font-medium">
        <span className="font-mono text-[11px] text-muted">A</span> {labels[each.a]}
        <span className="mx-2 font-normal text-muted">against</span>
        <span className="font-mono text-[11px] text-muted">B</span> {labels[each.b]}
      </h3>
      <dl className="border-b border-line">
        <Row term="Difference, A minus B"><Difference each={each} level={`${Math.round(report.level * 100)}%`} /></Row>
        <Row term={each.task_level ? 'Test on these tasks' : 'Test'}>
          <Test test={each.test} holm={each.p_holm ?? null} bonferroni={each.p_bonferroni ?? null} report={report} />
        </Row>
        {each.task_level && (
          <Row term="Test for tasks like these">
            <Test test={each.task_level} holm={each.task_level_p_holm ?? null} bonferroni={each.task_level_p_bonferroni ?? null} report={report} />
          </Row>
        )}
        <Row term="Tasks compared">
          <p>
            <span className="font-mono">{each.tasks}</span>
            {each.left_out > 0 && <span className="text-muted"> · {each.left_out} left out, not counted as failures ({leftOut})</span>}
          </p>
        </Row>
        <Row term="Smallest detectable difference">
          {effect.value === null ? <Missing reason={effect.reason} /> : (
            <p>
              <span className="font-mono">{size(effect.value)}</span>
              <span className="text-muted"> · a true difference this large would be found four times in five; a smaller one could be missed</span>
            </p>
          )}
        </Row>
      </dl>
    </section>
  )
}

export function Pairs({ report }: { report: Report }) {
  const labels = Object.fromEntries(report.runs.map((each) => [each.run.run_id, each.run.label]))
  return (
    <Section title="Pair by pair, on the same tasks" level={2}>
      <div className="flex flex-col gap-8">
        {report.comparisons.map((each) => <Pair key={`${each.a}-${each.b}`} each={each} labels={labels} report={report} />)}
      </div>
    </Section>
  )
}
