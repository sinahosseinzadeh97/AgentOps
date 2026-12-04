import type { PolicyResult } from './api'
import { DataTable, Section } from '../../shared/layout'
import { Notice, Unavailable } from '../../shared/ui'

function Violations({ policy }: { policy: PolicyResult }) {
  return (
    <div className="flex flex-col gap-3">
      <p className="font-mono text-[11px] text-muted">{policy.files_checked} files checked</p>
      {policy.violations.length === 0 ? <p className="text-muted">No violation on the lines this attempt changed.</p> : (
        <DataTable headings={['Rule', 'Location', 'Detail', 'Why the rule exists']}>
          {policy.violations.map((violation, index) => <tr key={index} className="border-t border-line">
            <th scope="row" className="py-2 pr-4 text-left font-mono text-[11px] font-normal">{violation.rule_id}</th>
            <td className="py-2 pr-4 font-mono text-[11px]">{violation.path}{violation.line !== null && `:${violation.line}`}</td>
            <td className="whitespace-pre-wrap py-2 pr-4">{violation.detail}</td>
            <td className="whitespace-pre-wrap py-2">{violation.reason}</td>
          </tr>)}
        </DataTable>
      )}
      {policy.skipped.length > 0 && <Section title="Skipped files"><ul>
        {policy.skipped.map((file, index) => <li key={index} className="whitespace-pre-wrap font-mono text-[11px] text-muted">
          {Object.entries(file).map(([key, value]) => `${key}: ${value}`).join(' · ')}
        </li>)}
      </ul></Section>}
    </div>
  )
}

export function PolicyResults({ policies }: { policies: PolicyResult[] }) {
  return (
    <Section title="Architecture policies" level={2}>
      {policies.length === 0 && <p className="text-muted">No policy is recorded for this task's repository.</p>}
      <div className="flex flex-col gap-5">
        {policies.map((policy, index) => <Section key={index} title={`${policy.policy} v${policy.version}`}>
          {policy.status === 'unavailable' ? <Notice tone="error"><Unavailable reason={policy.reason ?? 'Policy evaluation unavailable.'} /> {policy.reason}</Notice>
            : <Violations policy={policy} />}
        </Section>)}
      </div>
    </Section>
  )
}
