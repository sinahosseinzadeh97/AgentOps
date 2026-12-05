// A candidate's stored decision: the verdict, each criterion with what it found, and the reasons in words.
import type { Decision } from './api'
import { percent, plural } from './api'
import { DataTable } from '../../shared/layout'
import { Flag } from '../../shared/ui'

const VERDICT_TONE: Record<string, string> = {
  accept: 'border-ok/50 text-ok',
  reject: 'border-bad/50 text-bad',
  inconclusive: 'border-warn/50 text-warn',
  baseline: 'border-line text-muted',
}
const STATUS_TONE: Record<string, string> = { pass: 'text-ok', fail: 'text-bad', unavailable: 'text-warn' }
const CRITERION: Record<string, string> = {
  'no-critical-regression': 'No critical check regressed',
  'improvement-supported': 'The improvement is supported',
}

function Rates({ decision }: { decision: Decision }) {
  const before = decision.champion_rate ?? null
  const after = decision.candidate_rate ?? null
  if (before === null && after === null) return null
  const show = (rate: number | null): string => (rate === null ? 'unavailable' : percent(rate))
  return (
    <p className="font-mono text-[12px] text-muted">
      solved on development tasks: champion {show(before)} · candidate {show(after)}
    </p>
  )
}

function Regressions({ decision }: { decision: Decision }) {
  const regressions = decision.regressions ?? []
  if (regressions.length === 0) return null
  return (
    <DataTable headings={['Task', 'Critical check', 'What regressed']}>
      {regressions.map((each) => (
        <tr key={`${each.task}-${each.check}`} className="border-t border-line">
          <th scope="row" className="py-1.5 pr-4 text-left font-mono text-[11px] font-normal">{each.task}</th>
          <td className="py-1.5 pr-4 font-mono text-[11px] text-bad">{each.check}</td>
          <td className="py-1.5">{each.detail}</td>
        </tr>
      ))}
    </DataTable>
  )
}

function NotRecorded({ decision }: { decision: Decision }) {
  const unavailable = decision.unavailable ?? []
  if (unavailable.length === 0) return null
  return (
    <div>
      <p className="text-muted">
        Not recorded, so neither a pass nor a failure ({plural(unavailable.length, 'value')}):
      </p>
      <ul className="mt-1 text-[12px] text-muted">
        {unavailable.map((each) => (
          <li key={`${each.task}-${each.what}`}>
            <span className="font-mono text-[11px] text-ink">{each.task}</span> · <span className="font-mono text-[11px] text-warn">{each.what}</span>: {each.reason}
          </li>
        ))}
      </ul>
    </div>
  )
}

export function DecisionView({ decision }: { decision: Decision }) {
  const criteria = decision.criteria ?? []
  return (
    <div className="flex flex-col gap-2">
      <p className="flex flex-wrap items-baseline gap-x-2">
        <span className={`rounded-sm border px-1.5 font-mono text-[11px] ${VERDICT_TONE[decision.verdict] ?? 'border-line text-muted'}`}>
          {decision.verdict}
        </span>
        {decision.by && <span className="text-muted">by {decision.by}</span>}
        {decision.simulated && <Flag>simulated agent</Flag>}
      </p>
      {(decision.verdict !== 'accept' || criteria.length === 0) && (
        <ul className="flex flex-col gap-1">
          {decision.reasons.map((reason) => <li key={reason}>{reason}</li>)}
        </ul>
      )}
      {criteria.length > 0 && (
        <ul className="text-[12px]">
          {criteria.map((criterion) => (
            <li key={criterion.name}>
              <span className={`font-mono text-[11px] ${STATUS_TONE[criterion.status] ?? 'text-muted'}`}>{criterion.status}</span>
              {' · '}{CRITERION[criterion.name] ?? criterion.name}
              <span className="text-muted">: {criterion.detail}</span>
            </li>
          ))}
        </ul>
      )}
      <Rates decision={decision} />
      <Regressions decision={decision} />
      <NotRecorded decision={decision} />
      {decision.test?.note && <p className="text-[12px] text-dim">What the test asks: {decision.test.note}</p>}
    </div>
  )
}
