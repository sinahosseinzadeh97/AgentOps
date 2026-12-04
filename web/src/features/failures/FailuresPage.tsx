import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import type { FailureSummary } from './api'
import { FailuresDetail } from './FailuresDetail'
import { FeatureLayout, ListItem, QueryContent } from '../../shared/layout'
import { useSelection } from '../../shared/navigation'

type LabelsProps = { summary: FailureSummary; label: string | null; onSelect: (label: string | null) => void }

function Labels({ summary, label, onSelect }: LabelsProps) {
  return (
    <ul>
      <ListItem selected={label === null} onSelect={() => onSelect(null)}>All labels</ListItem>
      {summary.labels.map((item) => <ListItem key={item.label} selected={label === item.label} onSelect={() => onSelect(item.label)}>
        <span>{item.label}</span><span className="font-mono text-[11px] text-muted">{item.attempts}</span>
      </ListItem>)}
    </ul>
  )
}

export function FailuresPage() {
  const [label, select] = useSelection('failures')
  const summary = useQuery({ queryKey: ['failure-summary'], queryFn: api.summary })
  const failures = useQuery({ queryKey: ['failures', label], queryFn: () => api.failures(label) })
  return (
    <FeatureLayout title="Failures" list={
      <QueryContent query={summary} placement="list">{(data) => <Labels summary={data} label={label} onSelect={select} />}</QueryContent>
    }>
      <QueryContent query={summary}>{(data) => <FailuresDetail summary={data} label={label} failures={failures} />}</QueryContent>
    </FeatureLayout>
  )
}
