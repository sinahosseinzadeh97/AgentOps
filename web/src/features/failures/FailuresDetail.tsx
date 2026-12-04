import type { UseQueryResult } from '@tanstack/react-query'
import type { FailurePage, FailureSummary } from './api'
import { AgentGroups, KindLabel } from '../../shared/agents'
import { DataTable, QueryContent, Section } from '../../shared/layout'
import { openAttempt } from '../../shared/navigation'

function AgentCounts({ summary }: { summary: FailureSummary }) {
  return (
    <AgentGroups items={summary.agents} kind={(row) => row.agent.kind}>
      {(agents) => <DataTable headings={['Agent', 'Ended attempts', ...summary.labels.map((item) => item.label)]}>
        {agents.map((row) => <tr key={row.agent.id} className="border-t border-line">
          <th scope="row" className="py-2 pr-4 text-left font-medium">{row.agent.name}<KindLabel kind={row.agent.kind} /></th>
          <td className="py-2 pr-4 font-mono">{row.ended}</td>
          {summary.labels.map((label) => <td key={label.label} className="py-2 pr-4 font-mono">{row.labels[label.label] ?? 0}</td>)}
        </tr>)}
      </DataTable>}
    </AgentGroups>
  )
}

function FailureRows({ page }: { page: FailurePage }) {
  if (page.items.length === 0) return <p className="text-muted">No ended attempt has a failure label.</p>
  return (
    <div className="flex flex-col gap-3">
      <AgentGroups items={page.items} kind={(row) => row.agent_kind}>
        {(rows) => <DataTable headings={['Agent', 'Task', 'Attempt', 'Label', 'Rule', 'Evidence']}>
          {rows.map((row, index) => {
            const evidence = JSON.stringify(row.evidence)
            return <tr key={`${row.attempt_id}-${row.label}-${index}`} className="border-t border-line hover:bg-panel">
              <th scope="row" className="whitespace-nowrap py-2 pr-4 text-left font-normal">
                <button type="button" className="text-accent hover:underline" onClick={() => openAttempt(row.attempt_id)}>
                  <span className="sr-only">Open </span>
                  {row.agent_name}<KindLabel kind={row.agent_kind} />
                  <span className="sr-only">, {row.task_key}, attempt {row.attempt_no}, {row.label}</span>
                </button>
              </th>
              <td className="whitespace-nowrap py-2 pr-4 font-mono text-[11px]">{row.task_key}</td>
              <td className="py-2 pr-4 font-mono">{row.attempt_no}</td>
              <td className="whitespace-nowrap py-2 pr-4">{row.label}</td>
              <td className="min-w-72 whitespace-pre-wrap py-2 pr-4">{row.rule}</td>
              <td className="max-w-56 truncate py-2 font-mono text-[11px]" title={evidence}>{evidence.length > 120 ? `${evidence.slice(0, 120)}…` : evidence}</td>
            </tr>
          })}
        </DataTable>}
      </AgentGroups>
      {page.total > page.items.length && <p className="font-mono text-[11px] text-dim">showing {page.items.length} of {page.total}</p>}
    </div>
  )
}

type FailuresProps = { summary: FailureSummary; label: string | null; failures: UseQueryResult<FailurePage, Error> }

export function FailuresDetail({ summary, label, failures }: FailuresProps) {
  const selected = summary.labels.find((item) => item.label === label)
  return (
    <article className="flex flex-col gap-8 px-8 py-6">
      <header>
        <h2 className="text-[22px] font-semibold tracking-tight">{label ?? 'All failure labels'}</h2>
        {selected && <p className="mt-2 whitespace-pre-wrap text-muted">{selected.rule}</p>}
        <p className="mt-2 text-muted">{summary.labelled} of {summary.ended} ended attempts have at least one label</p>
      </header>
      <AgentCounts summary={summary} />
      <Section title="Labelled attempts"><QueryContent query={failures}>{(page) => <FailureRows page={page} />}</QueryContent></Section>
      <p className="text-muted">Labels come from fixed rules over recorded evidence, and only attempts that fell short are labelled. An attempt that fell short with no rule explaining it is unclassified; nothing is guessed.</p>
    </article>
  )
}
