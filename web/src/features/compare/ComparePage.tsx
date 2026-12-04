// The Compare page: owns the selection, the report query and the exports; what it renders stays presentational.
import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api, saveFile } from './api'
import type { Report } from './api'
import { ReportView } from './ReportView'
import { RunPicker } from './RunPicker'
import { ApiError, errorMessage } from '../../shared/api'
import { EmptyDetail, FeatureLayout, QueryContent } from '../../shared/layout'
import { useSelection } from '../../shared/navigation'
import { Button, Notice } from '../../shared/ui'

/** The guard refused these runs. The error's code is the rule, and the message names the runs. */
function Refusal({ error }: { error: Error }) {
  if (!(error instanceof ApiError) || error.status !== 409)
    return <div className="px-8 py-6"><Notice tone="error">{errorMessage(error)}</Notice></div>
  return (
    <section className="max-w-2xl px-8 py-6" role="alert">
      <h2 className="text-[22px] font-semibold tracking-tight">Not compared</h2>
      <p className="mt-2">
        Refused by the rule{' '}
        <span className="rounded-sm border border-warn/50 px-1.5 font-mono text-[12px] text-warn">{error.code.replaceAll('_', ' ')}</span>
      </p>
      <p className="mt-2 text-muted">{error.message}</p>
      <p className="mt-2 text-muted">No number was computed for these runs.</p>
    </section>
  )
}

export function ComparePage() {
  const [selection, select] = useSelection('compare')
  const [metric, setMetric] = useState('solved')
  const selected = selection ? selection.split(',').filter(Boolean) : []
  const runs = useQuery({ queryKey: ['runs'], queryFn: api.runs })
  const report = useQuery({
    queryKey: ['compare', selected, metric],
    queryFn: () => api.compare(selected, metric),
    enabled: selected.length >= 2,
  })
  const name = (found: Report, extension: string): string =>
    `comparison-${found.metric}-${found.dataset.name}-v${found.dataset.version}.${extension}`
  const markdown = useMutation({
    mutationFn: (found: Report) => api.markdown(selected, found.metric).then((text) => saveFile(name(found, 'md'), text, 'text/markdown')),
  })

  function toggle(runId: string): void {
    const next = selected.includes(runId) ? selected.filter((id) => id !== runId) : [...selected, runId]
    select(next.length > 0 ? next.join(',') : null)
  }

  return (
    <FeatureLayout
      title="Compare"
      action={selected.length > 0 ? <Button onClick={() => select(null)}>Clear</Button> : undefined}
      list={<QueryContent query={runs} placement="list">{(page) => <RunPicker runs={page.items} selected={selected} onToggle={toggle} />}</QueryContent>}
    >
      {selected.length < 2 ? (
        <EmptyDetail title="Pick two or more runs">
          Every pair of the runs you pick is compared task by task. Runs are compared only on the same frozen dataset
          version and with the same number of attempts per task, and a reference or simulated agent is never compared
          against a model agent.
        </EmptyDetail>
      ) : report.isError ? <Refusal error={report.error} /> : (
        <QueryContent query={report} loading="Comparing…">
          {(found) => (
            <ReportView
              report={found}
              onMetric={setMetric}
              onJson={() => saveFile(name(found, 'json'), JSON.stringify(found, null, 2), 'application/json')}
              onMarkdown={() => markdown.mutate(found)}
              exportError={markdown.error ? errorMessage(markdown.error) : null}
            />
          )}
        </QueryContent>
      )}
    </FeatureLayout>
  )
}
