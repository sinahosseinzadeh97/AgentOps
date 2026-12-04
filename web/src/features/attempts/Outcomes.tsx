import { Fragment } from 'react'
import type { UseQueryResult } from '@tanstack/react-query'
import type { Explanation } from './api'
import { ArtifactTable, CheckTable } from '../../shared/evidence'
import { DataTable, QueryContent, Section } from '../../shared/layout'
import type { MetricOut } from '../../shared/metrics'
import { OutcomeValue } from '../../shared/metrics'
import { METRICS, metricLabel } from '../../shared/metric-definitions'
import { Button, Unavailable } from '../../shared/ui'

type OutcomesProps = {
  metrics: MetricOut[]
  metric: string | null
  onExplain: (metric: string) => void
  explanation: UseQueryResult<Explanation, Error>
}

function ExplanationContent({ data }: { data: Explanation }) {
  return (
    <div className="flex flex-col gap-4 bg-panel p-3">
      <p className="whitespace-pre-wrap">{data.definition}</p>
      <p className="whitespace-pre-wrap text-muted">Source: {data.source}</p>
      <Section title="Evaluators"><CheckTable checks={data.evaluators} /></Section>
      <Section title="Supporting artifacts"><ArtifactTable artifacts={data.artifacts} /></Section>
    </div>
  )
}

export function Outcomes({ metrics, metric, onExplain, explanation }: OutcomesProps) {
  return (
    <Section title="Outcomes" level={2}>
      <DataTable headings={['Outcome', 'Value', 'Explanation']}>
        {METRICS.map((name) => {
          const outcome = metrics.find((item) => item.name === name)
          return (
            <Fragment key={name}>
              <tr className="border-t border-line">
                <th scope="row" className="py-2 pr-4 text-left font-normal">{metricLabel(name)}</th>
                <td className="py-2 pr-4">{!outcome ? <Unavailable reason="metric not recorded" />
                  : outcome.value === null ? <span className="text-muted">unavailable: {outcome.reason ?? 'not recorded'}</span>
                  : <OutcomeValue metric={outcome} />}</td>
                <td className="py-2"><Button aria-pressed={metric === name} aria-label={`Explain ${name}`} onClick={() => onExplain(name)}>Explain</Button></td>
              </tr>
              {metric === name && <tr><td colSpan={3} className="pb-3">
                <QueryContent query={explanation}>{(data) => <ExplanationContent data={data} />}</QueryContent>
              </td></tr>}
            </Fragment>
          )
        })}
      </DataTable>
    </Section>
  )
}
