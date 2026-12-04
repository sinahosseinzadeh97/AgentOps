import type { Overview } from './api'
import { Section } from '../../shared/layout'
import { Button, StateBadge } from '../../shared/ui'
import { openFailures } from '../../shared/navigation'

function StateCounts({ title, counts }: { title: string; counts: Record<string, number> }) {
  return (
    <div className="flex flex-wrap items-center gap-4">
      <p className="text-muted">{title}</p>
      {Object.entries(counts).map(([state, count]) => (
        <p key={state} className="flex items-center gap-2"><StateBadge state={state} /><span className="font-mono">{count}</span></p>
      ))}
      {Object.keys(counts).length === 0 && <p className="text-dim">None recorded.</p>}
    </div>
  )
}

export function OverviewCounts({ overview }: { overview: Overview }) {
  const evidence = overview.evidence
  return (
    <>
      <Section title="State" level={2}>
        <div className="flex flex-col gap-3">
          <StateCounts title="Experiments" counts={overview.experiments} />
          <StateCounts title="Attempts" counts={overview.attempts} />
        </div>
      </Section>
      <Section title="Evidence on hand" level={2}>
        <dl className="flex flex-wrap gap-6">
          <div><dt className="text-muted">Stored trajectories</dt><dd className="font-mono">{evidence.trajectories}</dd></div>
          <div><dt className="text-muted">Labelled attempts</dt><dd className="font-mono">{evidence.labelled_attempts}</dd></div>
          <div><dt className="text-muted">Policy evaluations</dt><dd className="font-mono">{evidence.policy_evaluations} <span className="text-dim">({evidence.policy_evaluations_unavailable} unavailable)</span></dd></div>
          <div><dt className="text-muted">Violations</dt><dd className="font-mono">{evidence.violations}</dd></div>
        </dl>
      </Section>
      <Section title="Failure labels" level={2}>
        {Object.keys(overview.labels).length === 0 ? <p className="text-muted">No ended attempt has a failure label.</p> : (
          <div className="flex flex-wrap gap-3">
            {Object.entries(overview.labels).map(([label, count]) => (
              <Button key={label} onClick={() => openFailures(label)}>{label} <span className="ml-2 font-mono text-muted">{count}</span></Button>
            ))}
          </div>
        )}
      </Section>
    </>
  )
}
