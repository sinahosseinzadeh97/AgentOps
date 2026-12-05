import { useQuery } from '@tanstack/react-query'
import { errorMessage, readiness } from './shared/api'
import { useView } from './shared/navigation'
import type { View } from './shared/navigation'
import { ExperimentsPage } from './features/experiments/ExperimentsPage'
import { ComparePage } from './features/compare/ComparePage'
import { OptimizationPage } from './features/optimization/OptimizationPage'
import { RepositoriesPage } from './features/repositories/RepositoriesPage'
import { DatasetsPage } from './features/datasets/DatasetsPage'
import { BuilderPage } from './features/builder/BuilderPage'
import { OverviewPage } from './features/overview/OverviewPage'
import { AttemptPage } from './features/attempts/AttemptPage'
import { FailuresPage } from './features/failures/FailuresPage'
import { GuardianPage } from './features/guardian/GuardianPage'

/** What the control plane depends on, checked live: the database and the pinned Harbor binary. */
function Readiness() {
  const ready = useQuery({ queryKey: ['ready'], queryFn: readiness, refetchInterval: 10000 })
  if (ready.isPending) {
    return <p className="font-mono text-[11px] text-dim">checking the API…</p>
  }
  if (ready.isError) {
    return (
      <p role="alert" className="font-mono text-[11px] text-bad" title={errorMessage(ready.error)}>
        API not reachable
      </p>
    )
  }
  return (
    <ul className="flex gap-4 font-mono text-[11px]" aria-label="Service readiness">
      {ready.data.map(([name, isOk]) => (
        <li key={name} className={isOk ? 'text-muted' : 'text-bad'}>
          {name} <span className={isOk ? 'text-ok' : 'text-bad'}>{isOk ? '✓' : '✗'}</span>
          <span className="sr-only">{isOk ? 'ready' : 'not ready'}</span>
        </li>
      ))}
    </ul>
  )
}

export function App() {
  const [view, selectView] = useView()
  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="relative flex shrink-0 flex-wrap items-center justify-between gap-4 border-b border-line px-4 py-2">
        <p className="font-semibold tracking-tight">
          AgentEval Studio
          <span className="ml-3 font-normal text-dim">
            evaluation, observability and optimization for coding agents
          </span>
        </p>
        <nav aria-label="Views" className="flex flex-wrap gap-4">
          {(['overview', 'experiments', 'compare', 'optimization', 'failures', 'guardian', 'repositories', 'datasets', 'builder'] satisfies View[]).map((name) => (
            <button
              type="button"
              key={name}
              onClick={() => selectView(name)}
              aria-current={view === name ? 'page' : undefined}
              className={`py-1 transition-colors duration-150 hover:text-accent ${view === name ? 'text-accent' : 'text-muted'}`}
            >
              {name.charAt(0).toUpperCase() + name.slice(1)}
            </button>
          ))}
        </nav>
        <Readiness />
      </header>
      <div className="min-h-0 flex-1">
        {view === 'overview' && <OverviewPage />}
        {view === 'experiments' && <ExperimentsPage />}
        {view === 'compare' && <ComparePage />}
        {view === 'optimization' && <OptimizationPage />}
        {view === 'attempt' && <AttemptPage />}
        {view === 'failures' && <FailuresPage />}
        {view === 'guardian' && <GuardianPage />}
        {view === 'repositories' && <RepositoriesPage />}
        {view === 'datasets' && <DatasetsPage />}
        {view === 'builder' && <BuilderPage />}
      </div>
    </div>
  )
}
