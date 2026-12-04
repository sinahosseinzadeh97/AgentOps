import type { UseQueryResult } from '@tanstack/react-query'
import type { AttemptDetail, Explanation } from './api'
import { ArtifactTable, EVIDENCE_BLOCK } from '../../shared/evidence'
import { DataTable, Section } from '../../shared/layout'
import { Notice, Score, Unavailable } from '../../shared/ui'
import { Outcomes } from './Outcomes'
import { PolicyResults } from './PolicyResults'

type SummaryProps = {
  attempt: AttemptDetail
  metric: string | null
  onExplain: (metric: string) => void
  explanation: UseQueryResult<Explanation, Error>
}

function Checks({ scores }: { scores: AttemptDetail['scores'] }) {
  return (
    <Section title="Checks" level={2}>
      <DataTable headings={['Check', 'Score']}>
        {Object.entries(scores).map(([name, value]) => (
          <tr key={name} className="border-t border-line">
            <th scope="row" className="py-2 pr-4 text-left font-mono text-[11px] font-normal">{name}</th>
            <td className="py-2"><Score value={value} /></td>
          </tr>
        ))}
      </DataTable>
    </Section>
  )
}

function FailureLabels({ labels }: { labels: AttemptDetail['labels'] }) {
  return (
    <Section title="Failure labels" level={2}>
      {labels.length === 0 && <p className="text-muted">No failure label: the attempt did not fall short, or has not ended.</p>}
      <div className="flex flex-col gap-4">
        {labels.map((label) => <div key={label.label}>
          <p className="font-medium">{label.label}</p>
          <p className="mb-2 whitespace-pre-wrap text-muted">{label.rule}</p>
          <pre className={EVIDENCE_BLOCK}>{JSON.stringify(label.evidence, null, 2)}</pre>
        </div>)}
      </div>
    </Section>
  )
}

function Lifecycle({ events }: { events: AttemptDetail['events'] }) {
  return (
    <Section title="Lifecycle" level={2}>
      <DataTable headings={['Try', 'Event', 'Local time']}>
        {events.map((event) => <tr key={event.id} className="border-t border-line font-mono text-[11px]">
          <th scope="row" className="py-2 pr-4 text-left font-normal">{event.try_no + 1}</th>
          <td className="py-2 pr-4">{event.event}</td>
          <td className="py-2"><time dateTime={event.at}>{new Date(event.at).toLocaleString()}</time></td>
        </tr>)}
      </DataTable>
    </Section>
  )
}

function Evidence({ attempt }: { attempt: AttemptDetail }) {
  const trajectory = attempt.artifacts.find((artifact) => artifact.kind === 'trajectory')
  return (
    <Section title="Evidence" level={2}>
      {!attempt.evidence_collected && <Notice>No evidence was collected: the attempt is {attempt.state}.</Notice>}
      <ArtifactTable artifacts={attempt.artifacts} />
      <p className="mt-3 text-muted">Trajectory counts</p>
      {attempt.trajectory === null ? <Unavailable reason={trajectory?.reason ?? 'trajectory not recorded'} />
        : <pre className={EVIDENCE_BLOCK}>{JSON.stringify(attempt.trajectory, null, 2)}</pre>}
    </Section>
  )
}

export function SummaryTab({ attempt, ...props }: SummaryProps) {
  return (
    <div className="flex flex-col gap-8">
      <Outcomes metrics={attempt.metrics} {...props} />
      <Checks scores={attempt.scores} />
      <FailureLabels labels={attempt.labels} />
      <PolicyResults policies={attempt.policies} />
      <Evidence attempt={attempt} />
      <Lifecycle events={attempt.events} />
    </div>
  )
}
