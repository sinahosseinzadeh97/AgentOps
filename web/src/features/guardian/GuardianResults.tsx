import type { GuardianPage } from './api'
import { AgentGroups, KindLabel } from '../../shared/agents'
import { DataTable } from '../../shared/layout'
import { openAttempt } from '../../shared/navigation'
import { Unavailable } from '../../shared/ui'

function ResultViolations({ result }: { result: GuardianPage['items'][number]['result'] }) {
  if (result.status === 'unavailable') return <span className="whitespace-pre-wrap text-warn">not evaluated: {result.reason ?? 'no reason recorded'}</span>
  if (result.violations.length === 0) return <span className="text-muted">none</span>
  return <ul>{result.violations.map((violation, index) => <li key={index} className="whitespace-pre-wrap">
    <span className="font-mono text-[11px]">{violation.rule_id} · {violation.path}{violation.line !== null && `:${violation.line}`}</span>
    <p>{violation.detail}</p>
  </li>)}</ul>
}

export function GuardianResults({ page }: { page: GuardianPage }) {
  if (page.items.length === 0) return <p className="text-muted">No evaluations match this selection.</p>
  return (
    <div className="flex flex-col gap-3">
      <AgentGroups items={page.items} kind={(row) => row.agent_kind}>
        {(rows) => <DataTable headings={['Agent', 'Task', 'Attempt', 'Status', 'Files checked', 'Violations']}>
          {rows.map((row, index) => <tr key={`${row.attempt_id}-${index}`} className="border-t border-line hover:bg-panel">
            <th scope="row" className="whitespace-nowrap py-2 pr-4 text-left font-normal">
              <button type="button" className="text-accent hover:underline" onClick={() => openAttempt(row.attempt_id)}>
                <span className="sr-only">Open </span>
                {row.agent_name}<KindLabel kind={row.agent_kind} />
                <span className="sr-only">, {row.task_key}, attempt {row.attempt_no}</span>
              </button>
            </th>
            <td className="whitespace-nowrap py-2 pr-4 font-mono text-[11px]">{row.task_key}</td>
            <td className="py-2 pr-4 font-mono">{row.attempt_no}</td>
            <td className="py-2 pr-4">{row.result.status}</td>
            <td className="py-2 pr-4 font-mono">{row.result.status === 'unavailable'
              ? <Unavailable reason={row.result.reason ?? 'policy evaluation unavailable'} /> : row.result.files_checked}</td>
            <td className="py-2"><ResultViolations result={row.result} /></td>
          </tr>)}
        </DataTable>}
      </AgentGroups>
      {page.total > page.items.length && <p className="font-mono text-[11px] text-dim">showing {page.items.length} of {page.total}</p>}
    </div>
  )
}
