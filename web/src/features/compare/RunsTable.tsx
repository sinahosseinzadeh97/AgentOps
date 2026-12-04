import type { Report, RunSummary } from './api'
import { percent, shortHash } from './api'
import { IntervalText, Reasons } from './Missing'
import { KindLabel } from '../../shared/agents'
import { IntervalLegend, IntervalMark } from '../../shared/intervals'
import { DataTable, Section } from '../../shared/layout'
import { Unavailable } from '../../shared/ui'

const HEAD = 'py-2 pr-4 text-left font-medium'

function leftOut(each: RunSummary): string {
  return Object.entries(each.reasons).map(([reason, count]) => `${count} × ${reason}`).join('; ')
}

function RateRow({ each, level }: { each: RunSummary; level: string }) {
  const rate = each.rate
  const interval = rate.low === null || rate.low === undefined || rate.high === null || rate.high === undefined
    ? 'no interval' : `${level} interval ${percent(rate.low)} to ${percent(rate.high)}`
  return (
    <tr className="border-t border-line">
      <th scope="row" className={HEAD}>{each.run.label}<KindLabel kind={each.run.agent_kind} /></th>
      <td className="py-2 pr-4 font-mono">
        {rate.value === null ? <Unavailable reason={rate.reason ?? 'not recorded'} /> : percent(rate.value)}
      </td>
      <td className="w-64 py-2 pl-1 pr-6">
        {rate.value !== null && <IntervalMark value={rate.value} low={rate.low} high={rate.high} min={0} max={1}
          label={`${each.run.label}: ${percent(rate.value)}, ${interval}, ${each.met} of ${each.decided} decided attempts`} />}
      </td>
      <td className="py-2 pr-4 font-mono"><IntervalText estimate={rate} show={percent} /></td>
      <td className="py-2 pr-4 font-mono">{each.met}<span className="text-dim">/{each.decided}</span></td>
      <td className="py-2 pr-4 font-mono">{each.unavailable}</td>
      <td className="py-2 font-mono text-[11px] text-muted" title={each.run.agent_config_hash}>{shortHash(each.run.agent_config_hash)}</td>
    </tr>
  )
}

function PassRows({ each }: { each: RunSummary }) {
  return each.passes.map((passed) => (
    <tr key={passed.k} className="border-t border-line">
      <th scope="row" className={HEAD}>{each.run.label}</th>
      <td className="py-2 pr-4 font-mono">{passed.k}</td>
      {[passed.at_least_one, passed.every_one].map((estimate, index) => (
        <td key={index} className="py-2 pr-4 font-mono">
          {estimate.value === null ? <Unavailable reason={estimate.reason ?? 'not recorded'} /> : percent(estimate.value)}
          <span className="ml-3 text-muted"><IntervalText estimate={estimate} show={percent} /></span>
        </td>
      ))}
      <td className="py-2 font-mono">{passed.at_least_one.n}</td>
    </tr>
  ))
}

export function RunsTable({ report }: { report: Report }) {
  const level = `${Math.round(report.level * 100)}%`
  const withGaps = report.runs.filter((each) => each.unavailable > 0)
  const passes = report.runs.flatMap((each) => each.passes.flatMap((passed) => [passed.at_least_one, passed.every_one]))
  return (
    <>
      <Section title="Rate per run" level={2}>
        <DataTable headings={['Run', 'Rate', '0% to 100%', `${level} interval`, 'Met / decided', 'Unavailable', 'Configuration']}>
          {report.runs.map((each) => <RateRow key={each.run.run_id} each={each} level={level} />)}
        </DataTable>
        <div className="mt-2"><IntervalLegend /></div>
        {withGaps.length > 0 && (
          <ul className="mt-2 text-[12px] text-muted">
            {withGaps.map((each) => (
              <li key={each.run.run_id}>
                {each.run.label}: {each.unavailable} left out of the rate, not counted as failures ({leftOut(each)})
              </li>
            ))}
          </ul>
        )}
        <Reasons title="Note" reasons={report.runs.map((each) => each.rate.note)} />
      </Section>
      <Section title="pass@k and pass^k" level={2}>
        {report.attempts_per_task === 1 ? (
          <p className="text-muted">With one attempt per task both equal the rate above. They need repeated attempts to say more.</p>
        ) : (
          <>
            <DataTable headings={['Run', 'k', `pass@k, ${level} interval`, `pass^k, ${level} interval`, 'Tasks']}>
              {report.runs.map((each) => <PassRows key={each.run.run_id} each={each} />)}
            </DataTable>
            <Reasons title="No interval" reasons={passes.filter((estimate) => estimate.value !== null).map((estimate) => estimate.reason)} />
            <Reasons title="Note" reasons={passes.map((estimate) => estimate.note)} />
          </>
        )}
      </Section>
    </>
  )
}
