// One comparison report: the runs on their own, every pair of them, cost and duration, and what it all rests on.
import type { Front, Report } from './api'
import { plural, shortHash } from './api'
import { Reasons } from './Missing'
import { Pairs } from './Pairs'
import { RunsTable } from './RunsTable'
import { KindLabel } from '../../shared/agents'
import { DataTable, Section } from '../../shared/layout'
import { METRICS, metricLabel } from '../../shared/metric-definitions'
import { JudgedBy } from '../../shared/metrics'
import { Button, Notice, Unavailable } from '../../shared/ui'

type ReportViewProps = {
  report: Report
  onMetric: (metric: string) => void
  onJson: () => void
  onMarkdown: () => void
  exportError: string | null
}

function Place({ front, run }: { front: Front | undefined; run: string }) {
  if (front?.front.includes(run)) return <>on the front</>
  if (front?.beaten.includes(run)) return <span className="text-muted">beaten</span>
  return <Unavailable reason={front?.unavailable[run] ?? 'not recorded'} />
}

function Costs({ report }: { report: Report }) {
  const [byCost, byDuration] = ['cost_usd', 'duration_seconds'].map((against) => report.fronts.find((front) => front.against === against))
  return (
    <Section title="Cost and duration" level={2}>
      <DataTable headings={['Run', 'Cost per attempt', 'Duration per attempt', 'Rate against cost', 'Rate against duration']}>
        {report.runs.map((each) => (
          <tr key={each.run.run_id} className="border-t border-line">
            <th scope="row" className="py-2 pr-4 text-left font-medium">{each.run.label}<KindLabel kind={each.run.agent_kind} /></th>
            <td className="py-2 pr-4 font-mono">
              {each.cost_usd.value === null ? <Unavailable reason={each.cost_usd.reason ?? 'not recorded'} /> : `$${each.cost_usd.value.toFixed(4)}`}
            </td>
            <td className="py-2 pr-4 font-mono">
              {each.duration_seconds.value === null ? <Unavailable reason={each.duration_seconds.reason ?? 'not recorded'} /> : `${each.duration_seconds.value.toFixed(1)} s`}
            </td>
            <td className="py-2 pr-4"><Place front={byCost} run={each.run.run_id} /></td>
            <td className="py-2"><Place front={byDuration} run={each.run.run_id} /></td>
          </tr>
        ))}
      </DataTable>
      <Reasons reasons={report.runs.map((each) => each.cost_usd.value === null ? each.cost_usd.reason : null)} />
      <Reasons reasons={report.runs.map((each) => each.duration_seconds.value === null ? each.duration_seconds.reason : null)} />
      <p className="mt-2 text-[12px] text-dim">
        A run is on a front when no other run has at least its rate for no more cost (or time) and is better on one of the two.
        An unrecorded cost is unavailable, never zero, so such a run has no place on the cost front.
      </p>
    </Section>
  )
}

function Basis({ report }: { report: Report }) {
  return (
    <>
      <Section title="Methods and corrections" level={2}>
        <dl className="flex flex-col gap-2">
          {Object.entries(report.methods).map(([name, text]) => (
            <div key={name} className="grid grid-cols-[13rem_minmax(0,1fr)] gap-x-6">
              <dt className="text-muted">{name.replaceAll('_', ' ')}</dt>
              <dd>{text}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-3 font-mono text-[12px] text-muted">
          {Math.round(report.level * 100)}% intervals · alpha {report.alpha} · {report.resamples} bootstrap resamples · seed {report.seed} ·
          {' '}Holm and Bonferroni over all {plural(report.family, 'comparison')} of this report
        </p>
      </Section>
      <Section title="What this report does not show" level={2}>
        <ul className="flex list-disc flex-col gap-1 pl-5 text-muted">
          {report.caveats.map((caveat) => <li key={caveat}>{caveat}</li>)}
        </ul>
      </Section>
    </>
  )
}

export function ReportView({ report, onMetric, onJson, onMarkdown, exportError }: ReportViewProps) {
  const dataset = report.dataset
  return (
    <article className="flex flex-col gap-8 px-8 py-6">
      <header className="flex items-start justify-between gap-6">
        <div>
          <h2 className="text-[22px] font-semibold tracking-tight">{metricLabel(report.metric)}: {report.runs.length} runs compared<JudgedBy sources={report.judged_by ?? []} /></h2>
          <p className="mt-1 text-muted">
            <span className="font-mono text-ink">{dataset.name} v{dataset.version}</span> · {plural(dataset.tasks, 'task')} ·{' '}
            {plural(report.attempts_per_task, 'attempt')} per task · integrity{' '}
            <span className="font-mono" title={dataset.integrity_hash ?? undefined}>{shortHash(dataset.integrity_hash)}</span>
          </p>
          <p className="mt-1 text-muted">{report.definition}</p>
        </div>
        <div className="flex shrink-0 gap-2">
          <Button onClick={onJson}>Export JSON</Button>
          <Button onClick={onMarkdown}>Export Markdown</Button>
        </div>
      </header>
      {exportError && <Notice tone="error">{exportError}</Notice>}
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Outcome compared">
        {METRICS.map((name) => (
          <Button key={name} aria-pressed={report.metric === name} variant={report.metric === name ? 'primary' : 'quiet'} onClick={() => onMetric(name)}>
            {metricLabel(name)}
          </Button>
        ))}
      </div>
      {report.runs.some((each) => each.run.agent_kind !== 'real') && <Notice>
        Deterministic reference executions: agents marked reference or simulated call no model. These numbers show that the
        method runs; they are no evidence about any real agent.
      </Notice>}
      <RunsTable report={report} />
      <Pairs report={report} />
      <Costs report={report} />
      <Basis report={report} />
    </article>
  )
}
