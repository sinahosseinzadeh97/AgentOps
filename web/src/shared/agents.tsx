import type { ReactNode } from 'react'
import { Section } from './layout'
import { splitAgents } from './agent-groups'

const KIND_LABEL: Record<string, string> = { reference: 'reference', simulated: 'simulated', real: 'model' }

export function KindLabel({ kind }: { kind: string }) {
  return <span className="ml-2 font-mono text-[11px] font-normal text-muted">{KIND_LABEL[kind] ?? kind}</span>
}

type AgentGroupsProps<T> = { items: T[]; kind: (item: T) => string; children: (items: T[]) => ReactNode }

export function AgentGroups<T>({ items, kind, children }: AgentGroupsProps<T>) {
  return (
    <div className="flex flex-col gap-5">
      {splitAgents(items, kind).map((group) => (
        <Section key={group.title} title={group.title}>
          {group.noModel && (
            <p className="mb-2 text-muted">These agents call no model. Their results verify the pipeline, not an agent.</p>
          )}
          {children(group.items)}
        </Section>
      ))}
    </div>
  )
}
