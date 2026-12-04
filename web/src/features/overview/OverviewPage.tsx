import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import { QueryContent } from '../../shared/layout'
import { OverviewCounts } from './OverviewCounts'
import { RecentExperiments } from './RecentExperiments'

export function OverviewPage() {
  const [expanded, setExpanded] = useState<{ runId: string; metric: string } | null>(null)
  const overview = useQuery({ queryKey: ['overview'], queryFn: api.overview })
  const explanation = useQuery({
    queryKey: ['rate-explanation', expanded?.runId, expanded?.metric],
    queryFn: () => api.explain(expanded?.runId ?? '', expanded?.metric ?? ''),
    enabled: expanded !== null,
  })
  function toggle(runId: string, metric: string): void {
    setExpanded((current) => current?.runId === runId && current.metric === metric ? null : { runId, metric })
  }
  return (
    <main className="relative h-full overflow-y-auto">
      <QueryContent query={overview}>
        {(data) => (
          <article className="flex flex-col gap-8 px-8 py-6">
            <h1 className="text-[22px] font-semibold tracking-tight">Overview</h1>
            <OverviewCounts overview={data} />
            <RecentExperiments experiments={data.recent} expanded={expanded} explanation={explanation} onToggle={toggle} />
          </article>
        )}
      </QueryContent>
    </main>
  )
}
