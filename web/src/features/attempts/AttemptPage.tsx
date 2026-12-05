import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import { AttemptHeader } from './AttemptHeader'
import { SummaryTab } from './SummaryTab'
import { TraceTab } from './TraceTab'
import { DiffTab } from './DiffTab'
import { VerifierTab } from './VerifierTab'
import { JudgesTab } from './JudgesTab'
import { EmptyDetail, QueryContent } from '../../shared/layout'
import { useSelection } from '../../shared/navigation'
import { Button } from '../../shared/ui'

const TABS = ['Summary', 'Trace', 'Diff', 'Verifier', 'Judges']

function useAttemptPage(id: string) {
  const [tab, setTab] = useState('Summary')
  const [offset, setOffset] = useState(0)
  const [metric, setMetric] = useState<string | null>(null)
  const detail = useQuery({ queryKey: ['attempt', id], queryFn: () => api.attempt(id) })
  const trajectory = detail.data?.artifacts.find((artifact) => artifact.kind === 'trajectory')
  const trace = useQuery({
    queryKey: ['attempt', id, 'trace', offset], queryFn: () => api.trace(id, offset),
    enabled: tab === 'Trace' && trajectory?.status === 'stored',
  })
  const diff = useQuery({
    queryKey: ['attempt', id, 'artifact', 'diff'], queryFn: () => api.artifact(id, 'diff'),
    enabled: tab === 'Diff' && detail.isSuccess,
  })
  const checks = useQuery({
    queryKey: ['attempt', id, 'checks'], queryFn: () => api.checks(id),
    enabled: tab === 'Verifier' && detail.isSuccess,
  })
  const verifier = useQuery({
    queryKey: ['attempt', id, 'artifact', 'verifier-output'], queryFn: () => api.artifact(id, 'verifier-output'),
    enabled: tab === 'Verifier' && detail.isSuccess,
  })
  const explanation = useQuery({
    queryKey: ['attempt', id, 'explain', metric], queryFn: () => api.explain(id, metric ?? ''),
    enabled: tab === 'Summary' && metric !== null && detail.isSuccess,
  })
  function toggleMetric(name: string): void { setMetric((current) => current === name ? null : name) }
  return { tab, setTab, offset, setOffset, metric, toggleMetric, detail, trace, diff, checks, verifier, explanation }
}

function AttemptContent({ id }: { id: string }) {
  const page = useAttemptPage(id)
  return (
    <QueryContent query={page.detail}>
      {(attempt) => (
        <article className="flex flex-col gap-8 px-8 py-6">
          <AttemptHeader attempt={attempt} />
          <div className="flex gap-2" role="group" aria-label="Attempt tabs">
            {TABS.map((tab) => <Button key={tab} aria-pressed={page.tab === tab} onClick={() => page.setTab(tab)}>{tab}</Button>)}
          </div>
          {page.tab === 'Summary' && <SummaryTab attempt={attempt} metric={page.metric} onExplain={page.toggleMetric} explanation={page.explanation} />}
          {page.tab === 'Trace' && <TraceTab attempt={attempt} query={page.trace} offset={page.offset} onOffset={page.setOffset} />}
          {page.tab === 'Diff' && <DiffTab query={page.diff} />}
          {page.tab === 'Verifier' && <VerifierTab checks={page.checks} output={page.verifier} />}
          {page.tab === 'Judges' && <JudgesTab attemptId={id} />}
        </article>
      )}
    </QueryContent>
  )
}

export function AttemptPage() {
  const [id] = useSelection('attempt')
  return (
    <main className="relative h-full overflow-y-auto">
      {id === null ? <EmptyDetail title="Open an attempt">An attempt is opened from an experiment, the failures list or the Guardian.</EmptyDetail>
        : <AttemptContent key={id} id={id} />}
    </main>
  )
}
