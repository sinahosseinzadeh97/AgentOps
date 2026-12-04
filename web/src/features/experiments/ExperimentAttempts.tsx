import type { components } from '../../api-types'
import type { Agent, Attempt, Experiment } from './api'
import { phaseLabel } from './live'
import { AgentGroups, KindLabel } from '../../shared/agents'
import { DataTable, Section } from '../../shared/layout'
import { OutcomeValue } from '../../shared/metrics'
import { METRICS, metricLabel } from '../../shared/metric-definitions'
import { openAttempt } from '../../shared/navigation'
import { Score, StateBadge, Unavailable } from '../../shared/ui'

type Events = Record<string, components['schemas']['EventOut']>
type AttemptRowProps = { agent: Agent; attempt: Attempt; evaluators: string[]; phase: string | undefined }

function AttemptState({ attempt, phase }: Pick<AttemptRowProps, 'attempt' | 'phase'>) {
  return (
    <>
      <StateBadge state={attempt.state} />
      {attempt.state === 'running' && phase && <span className="ml-2 font-mono text-[11px] text-muted">{phaseLabel(phase)}</span>}
      {attempt.try_no > 0 && <span className="ml-1.5 font-mono text-[11px] text-warn" title="Tries after an infrastructure failure">try {attempt.try_no + 1}</span>}
    </>
  )
}

function AttemptRow({ agent, attempt, evaluators, phase }: AttemptRowProps) {
  const duration = attempt.started_at && attempt.finished_at
    ? `${((Date.parse(attempt.finished_at) - Date.parse(attempt.started_at)) / 1000).toFixed(1)}s` : null
  return (
    <tr className="border-t border-line hover:bg-panel">
      <th scope="row" className="whitespace-nowrap py-1.5 pr-4 text-left font-normal">{agent.name}<KindLabel kind={agent.kind} /></th>
      <td className="max-w-56 truncate py-1.5 pr-4 font-mono text-[12px]" title={attempt.task_key}>
        <button type="button" className="text-accent hover:underline" onClick={() => openAttempt(attempt.id)}>{attempt.task_key}</button>
      </td>
      <td className="py-1.5 pr-4 font-mono">{attempt.attempt_no}</td>
      <td className="whitespace-nowrap py-1.5 pr-4"><AttemptState attempt={attempt} phase={phase} /></td>
      {METRICS.map((name) => {
        const metric = attempt.metrics.find((item) => item.name === name)
        return <td key={name} className="py-1.5 pr-4">{metric ? <OutcomeValue metric={metric} /> : <Unavailable reason="metric not recorded" />}</td>
      })}
      {evaluators.map((evaluator) => <td key={evaluator} className="py-1.5 pr-4 text-center font-mono"><Score value={attempt.scores[evaluator]} /></td>)}
      <td className="py-1.5 pr-4 font-mono text-[11px] text-muted">{attempt.network_enforcement ?? <Unavailable reason="not started" />}</td>
      <td className="py-1.5 pr-4 font-mono">{attempt.cost_usd !== null ? `$${attempt.cost_usd}` : <Unavailable reason="this agent reports no usage" />}</td>
      <td className="py-1.5 font-mono text-muted">{duration ?? <Unavailable reason="not finished" />}</td>
    </tr>
  )
}

export function ExperimentAttempts({ experiment, events }: { experiment: Experiment; events: Events }) {
  const evaluators = [...new Set(experiment.runs.flatMap((run) => run.attempts.flatMap((attempt) => Object.keys(attempt.scores))))]
  const headings = ['Agent', 'Task', '#', 'State', ...METRICS.map(metricLabel), ...evaluators, 'Network', 'Cost', 'Time']
  return (
    <Section title="Attempts">
      <AgentGroups items={experiment.runs.filter((run) => run.attempts.length > 0)} kind={(run) => run.agent.kind}>
        {(runs) => <DataTable headings={headings}>
          {runs.flatMap((run) => run.attempts.map((attempt) => <AttemptRow key={attempt.id} agent={run.agent} attempt={attempt}
            evaluators={evaluators} phase={events[attempt.id]?.event} />))}
        </DataTable>}
      </AgentGroups>
    </Section>
  )
}
