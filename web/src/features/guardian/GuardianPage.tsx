import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import type { Policy } from './api'
import { GuardianDetail } from './GuardianDetail'
import { EmptyDetail, FeatureLayout, ListItem, QueryContent } from '../../shared/layout'
import { useSelection } from '../../shared/navigation'

type PolicyListProps = { policies: Policy[]; selected: string | null; onSelect: (id: string) => void }

function PolicyList({ policies, selected, onSelect }: PolicyListProps) {
  if (policies.length === 0) return <p className="px-4 py-2 text-muted">No policies recorded.</p>
  return (
    <ul>{policies.map((policy) => <ListItem key={policy.id} selected={selected === policy.id} onSelect={() => onSelect(policy.id)}>
      <span className="min-w-0">
        <span className="block truncate font-medium">{policy.name} v{policy.version}</span>
        <span className="block font-mono text-[11px] text-muted">{policy.repo}</span>
        <span className="block font-mono text-[11px] text-dim">{policy.evaluations} evaluations · {policy.violations} violations</span>
      </span>
    </ListItem>)}</ul>
  )
}

function PolicyContent({ policy }: { policy: Policy }) {
  const [violationsOnly, setViolationsOnly] = useState(false)
  const results = useQuery({
    queryKey: ['guardian', policy.id, violationsOnly], queryFn: () => api.results(policy.id, violationsOnly),
  })
  return <GuardianDetail policy={policy} results={results} violationsOnly={violationsOnly} onViolationsOnly={setViolationsOnly} />
}

export function GuardianPage() {
  const [id, select] = useSelection('guardian')
  const policies = useQuery({ queryKey: ['policies'], queryFn: api.policies })
  return (
    <FeatureLayout title="Guardian" list={
      <QueryContent query={policies} placement="list">{(data) => <PolicyList policies={data.items} selected={id} onSelect={select} />}</QueryContent>
    }>
      <QueryContent query={policies}>{(data) => {
        if (data.items.length === 0) return <EmptyDetail title="Add an architecture policy">Run <code className="font-mono text-[12px]">uv run aes policy add demo/policies/ledgerly.toml</code> to record a policy.</EmptyDetail>
        const policy = data.items.find((item) => item.id === id)
        return policy ? <PolicyContent key={policy.id} policy={policy} /> : <EmptyDetail title="Pick a policy version">Select a policy to see its rules and recorded evaluations.</EmptyDetail>
      }}</QueryContent>
    </FeatureLayout>
  )
}
