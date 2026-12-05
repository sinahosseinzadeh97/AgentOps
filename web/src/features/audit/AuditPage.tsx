// The audit log: what people decided, newest first. It is written by the database and cannot be edited.
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ACTIONS, api } from './api'
import type { AuditEntry } from './api'
import { EVIDENCE_BLOCK } from '../../shared/evidence'
import { FIELD } from '../../shared/forms'
import { DataTable, QueryContent } from '../../shared/layout'
import { openAttempt } from '../../shared/navigation'

const CELL = 'py-2 pr-4 align-top'

/** What an entry is about. An override links to the attempt it ruled on. */
function Subject({ subject }: { subject: string }) {
  const [kind, id] = [subject.slice(0, subject.indexOf(':')), subject.slice(subject.indexOf(':') + 1)]
  if (kind !== 'attempt') return <span className="font-mono text-[12px]">{subject}</span>
  return <button type="button" className="font-mono text-[12px] text-accent hover:underline" onClick={() => openAttempt(id)}>{subject}</button>
}

function Entries({ entries }: { entries: AuditEntry[] }) {
  if (entries.length === 0) return <p className="text-muted">Nothing recorded yet.</p>
  return (
    <DataTable headings={['When', 'Who', 'Action', 'Subject', 'Detail']}>
      {entries.map((entry) => (
        <tr key={entry.id} className="border-t border-line">
          <td className={`${CELL} whitespace-nowrap font-mono text-[11px] text-muted`}>{new Date(entry.at).toLocaleString()}</td>
          <th scope="row" className={`${CELL} text-left font-medium`}>{entry.actor}</th>
          <td className={`${CELL} font-mono text-[12px]`}>{entry.action}</td>
          <td className={CELL}><Subject subject={entry.subject} /></td>
          <td className={CELL}><pre className={EVIDENCE_BLOCK}>{JSON.stringify(entry.detail, null, 1)}</pre></td>
        </tr>
      ))}
    </DataTable>
  )
}

export function AuditPage() {
  const [action, setAction] = useState('')
  const audit = useQuery({ queryKey: ['audit', action], queryFn: () => api.audit(action) })
  return (
    <main className="relative h-full overflow-y-auto">
      <article className="flex flex-col gap-6 px-8 py-6">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-[22px] font-semibold tracking-tight">Audit</h1>
            <p className="mt-1 max-w-2xl text-muted">
              Every override, every consent granted or revoked and every agent registered. The database writes these rows itself and refuses any change to them.
            </p>
          </div>
          <div className="flex flex-col gap-1.5">
            <label htmlFor="audit-action" className="text-muted">Action</label>
            <select id="audit-action" className={FIELD} value={action} onChange={(event) => setAction(event.target.value)}>
              <option value="">every action</option>
              {ACTIONS.map((name) => <option key={name} value={name}>{name}</option>)}
            </select>
          </div>
        </header>
        <QueryContent query={audit}>
          {(data) => (
            <>
              <p className="font-mono text-[11px] text-dim">{data.total} {data.total === 1 ? 'entry' : 'entries'}{data.total > data.items.length && `, the newest ${data.items.length} shown`}</p>
              <Entries entries={data.items} />
            </>
          )}
        </QueryContent>
      </article>
    </main>
  )
}
