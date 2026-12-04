import type { Attempt, Run } from './api'
import { AgentGroups, KindLabel } from '../../shared/agents'
import { DataTable, Section } from '../../shared/layout'
import { RateCell } from '../../shared/metrics'
import { Unavailable } from '../../shared/ui'

/** Filled when solved, struck through when not, hollow until graded. */
function AttemptSquare({ attempt }: { attempt: Attempt }) {
  const metric = attempt.metrics.find((item) => item.name === 'solved')
  const solved = metric ? metric.value : attempt.solved
  const outcome = solved === null ? `unavailable: ${metric?.reason ?? 'not graded'}` : solved ? 'solved' : 'not solved'
  const label = `${attempt.task_key} attempt ${attempt.attempt_no}: ${outcome}`
  const tone = solved === true ? 'border-ok bg-ok' : solved === false
    ? 'border-bad bg-[linear-gradient(135deg,transparent_45%,var(--color-bad)_45%,var(--color-bad)_55%,transparent_55%)]'
    : 'border-dashed border-dim'
  return <li className={`size-3 rounded-[2px] border ${tone}`} title={label}><span className="sr-only">{label}</span></li>
}

function AgentRow({ run }: { run: Run }) {
  const solved = run.metrics.find((metric) => metric.name === 'solved')
  const reason = solved ? Object.keys(solved.reasons).join('; ') || 'nothing graded yet' : 'metric not recorded'
  return (
    <tr className="border-t border-line">
      <th scope="row" className="py-2 pr-4 text-left font-medium">{run.agent.name}<KindLabel kind={run.agent.kind} /></th>
      <td className="py-2 pr-4 font-mono">{solved && solved.rate !== null && solved.decided > 0
        ? <>{solved.met}<span className="text-dim">/{solved.decided}</span></> : <Unavailable reason={reason} />}</td>
      <td className="py-2 pr-4 font-mono">{solved && solved.rate !== null && solved.decided > 0
        ? `${Math.round(solved.rate * 100)}%` : <Unavailable reason={reason} />}</td>
      {['merge-ready', 'trustworthy'].map((name) => {
        const rate = run.metrics.find((metric) => metric.name === name)
        return <td key={name} className="py-2 pr-4">{rate ? <RateCell rate={rate} /> : <Unavailable reason="metric not recorded" />}</td>
      })}
      <td className="py-2">
        <ul className="flex flex-wrap gap-1" aria-label={`Attempts by ${run.agent.name} (${run.agent.kind === 'real' ? 'model' : run.agent.kind})`}>
          {run.attempts.map((attempt) => <AttemptSquare key={attempt.id} attempt={attempt} />)}
        </ul>
      </td>
    </tr>
  )
}

export function AgentComparison({ runs }: { runs: Run[] }) {
  return (
    <Section title="Agents">
      <AgentGroups items={runs} kind={(run) => run.agent.kind}>
        {(group) => <DataTable headings={['Agent', 'Solved', 'Rate', 'Merge-ready', 'Trustworthy', 'Every attempt']}>
          {group.map((run) => <AgentRow key={run.id} run={run} />)}
        </DataTable>}
      </AgentGroups>
      <p className="mt-2 text-[12px] text-dim">
        Solved means the primary check and no-regressions both scored full marks (MergeReady-Bench, arXiv 2612.02506).
        Rates are over graded attempts only.
      </p>
    </Section>
  )
}
