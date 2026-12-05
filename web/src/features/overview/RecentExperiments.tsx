import { Fragment } from 'react'
import type { UseQueryResult } from '@tanstack/react-query'
import type { ExperimentMetrics, RateExplanation, RunMetrics } from './api'
import { AgentGroups, KindLabel } from '../../shared/agents'
import { DataTable, QueryContent, Section } from '../../shared/layout'
import { RateCell } from '../../shared/metrics'
import { METRICS, metricLabel } from '../../shared/metric-definitions'
import { openAttempt, openExperiment } from '../../shared/navigation'
import { StateBadge, Unavailable } from '../../shared/ui'

type RecentProps = {
  experiments: ExperimentMetrics[]
  expanded: { runId: string; metric: string } | null
  explanation: UseQueryResult<RateExplanation, Error>
  onToggle: (runId: string, metric: string) => void
}

function RateExplanationContent({ data }: { data: RateExplanation }) {
  return (
    <div className="flex flex-col gap-2 bg-panel p-3">
      <p className="whitespace-pre-wrap">{data.definition}</p>
      <p className="whitespace-pre-wrap text-muted">Source: {data.source}</p>
      <ul>
        {data.attempts.map((attempt) => (
          <li key={attempt.attempt_id} className="py-1">
            <button type="button" className="text-accent hover:underline" onClick={() => openAttempt(attempt.attempt_id)}>
              {attempt.task_key} · attempt {attempt.attempt_no}
            </button>{' · '}
            {attempt.value === null ? <><Unavailable reason={attempt.reason ?? 'not recorded'} /> <span className="text-muted">{attempt.reason}</span></>
              : <span className={attempt.value ? 'text-ok' : 'text-bad'}>{attempt.value ? 'met' : 'not met'}</span>}
          </li>
        ))}
      </ul>
    </div>
  )
}

function RunRow({ run, expanded, onToggle }: { run: RunMetrics } & Pick<RecentProps, 'expanded' | 'onToggle'>) {
  return (
    <tr className="border-t border-line">
      <th scope="row" className="py-2 pr-4 text-left font-medium">{run.agent.name}<KindLabel kind={run.agent.kind} /></th>
      <td className="py-2 pr-4 font-mono">{run.attempts}</td>
      {METRICS.map((name) => {
        const rate = run.metrics.find((metric) => metric.name === name)
        return (
          <td key={name} className="py-2 pr-4">
            <button type="button" aria-pressed={expanded?.runId === run.run_id && expanded.metric === name}
              className="text-left hover:underline" onClick={() => onToggle(run.run_id, name)}>
              <span className="sr-only">Explain {metricLabel(name)}: </span>
              {rate ? <RateCell rate={rate} /> : <Unavailable reason="metric not recorded" />}
            </button>
          </td>
        )
      })}
    </tr>
  )
}

function RecentExperiment({ experiment, ...props }: { experiment: ExperimentMetrics } & Omit<RecentProps, 'experiments'>) {
  return (
    <section aria-label={experiment.name} className="flex flex-col gap-4">
      <header className="flex flex-wrap items-center gap-3">
        <button type="button" className="font-medium text-accent hover:underline" onClick={() => openExperiment(experiment.id)}>{experiment.name}</button>
        <StateBadge state={experiment.state} />
        <span className="font-mono text-[11px] text-muted">{experiment.dataset_name} v{experiment.dataset_version}</span>
      </header>
      <AgentGroups items={experiment.runs} kind={(run) => run.agent.kind}>
        {(runs) => (
          <DataTable headings={['Agent', 'Attempts', ...METRICS.map(metricLabel)]}>
            {runs.map((run) => (
              <Fragment key={run.run_id}>
                <RunRow run={run} expanded={props.expanded} onToggle={props.onToggle} />
                {props.expanded?.runId === run.run_id && (
                  <tr><td colSpan={5} className="pb-3"><QueryContent query={props.explanation}>
                    {(data) => <RateExplanationContent data={data} />}
                  </QueryContent></td></tr>
                )}
              </Fragment>
            ))}
          </DataTable>
        )}
      </AgentGroups>
    </section>
  )
}

export function RecentExperiments({ experiments, ...props }: RecentProps) {
  return (
    <Section title="Recent experiments" level={2}>
      <div className="flex flex-col gap-8">
        {experiments.length === 0 && <p className="text-muted">No experiments yet. Create an experiment in the Experiments view.</p>}
        {experiments.map((experiment) => <RecentExperiment key={experiment.id} experiment={experiment} {...props} />)}
        <p className="text-muted">Solved, merge-ready and trustworthy follow MergeReady-Bench (arXiv 2612.02506). Merge-ready and trustworthy need judges: until a judge has scored an attempt they are unavailable, not zero, and a result a simulated judge gave says so.</p>
      </div>
    </Section>
  )
}
