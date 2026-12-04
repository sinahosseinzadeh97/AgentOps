import type { components } from '../api-types'
import { DataTable } from './layout'
import { Score, Unavailable } from './ui'

export const EVIDENCE_BLOCK = 'max-h-80 overflow-auto whitespace-pre-wrap break-words border border-line bg-panel p-3 font-mono text-[11px]'

export function Redactions({ counts }: { counts: components['schemas']['ArtifactOut']['redactions'] }) {
  const total = Object.values(counts).reduce((sum, count) => sum + count, 0)
  const detail = Object.entries(counts).map(([kind, count]) => `${kind}: ${count}`).join('; ')
  return <span className="font-mono text-[11px] text-dim" title={detail}>{total} secrets redacted</span>
}

export function ArtifactTable({ artifacts }: { artifacts: components['schemas']['ArtifactOut'][] }) {
  return (
    <DataTable headings={['Kind', 'Status', 'Size', 'SHA256', 'Redactions']}>
      {artifacts.map((artifact) => (
        <tr key={artifact.kind} className="border-t border-line">
          <th scope="row" className="py-2 pr-4 text-left font-normal">{artifact.kind}</th>
          <td className="py-2 pr-4">{artifact.status === 'unavailable'
            ? <Unavailable reason={artifact.reason ?? 'not recorded'} /> : artifact.status}</td>
          <td className="py-2 pr-4 font-mono">{artifact.size_bytes === null
            ? <Unavailable reason={artifact.reason ?? 'size not recorded'} /> : `${artifact.size_bytes} B`}</td>
          <td className="py-2 pr-4 font-mono text-[11px]">{artifact.sha256?.slice(0, 12) ??
            <Unavailable reason={artifact.reason ?? 'hash not recorded'} />}</td>
          <td className="py-2"><Redactions counts={artifact.redactions} /></td>
        </tr>
      ))}
    </DataTable>
  )
}

export function CheckTable({ checks }: { checks: components['schemas']['CheckOut'][] }) {
  return (
    <DataTable headings={['Check', 'Kind', 'Score', 'Status', 'Feedback']}>
      {checks.map((check) => (
        <tr key={check.evaluator_id} className="border-t border-line">
          <th scope="row" className="py-2 pr-4 text-left font-mono text-[11px] font-normal">{check.evaluator_id}</th>
          <td className="py-2 pr-4">{check.kind}</td>
          <td className="py-2 pr-4"><Score value={check.score} /></td>
          <td className="py-2 pr-4">{check.status}</td>
          <td className="py-2">{check.feedback === null ? <Unavailable reason="feedback not recorded" />
            : <pre className={EVIDENCE_BLOCK}>{check.feedback}</pre>}</td>
        </tr>
      ))}
    </DataTable>
  )
}
