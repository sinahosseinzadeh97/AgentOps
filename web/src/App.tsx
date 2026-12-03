import { useQuery } from '@tanstack/react-query'
import { api, errorMessage } from './api'
import { ExperimentsPage } from './ExperimentsPage'

/** What the control plane depends on, checked live: the database and the pinned Harbor binary. */
function Readiness() {
  const ready = useQuery({ queryKey: ['ready'], queryFn: api.ready, refetchInterval: 10000 })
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
      {Object.entries(ready.data.checks).map(([name, isOk]) => (
        <li key={name} className={isOk ? 'text-muted' : 'text-bad'}>
          {name} <span className={isOk ? 'text-ok' : 'text-bad'}>{isOk ? '✓' : '✗'}</span>
          <span className="sr-only">{isOk ? 'ready' : 'not ready'}</span>
        </li>
      ))}
    </ul>
  )
}

export function App() {
  return (
    <div className="flex h-full flex-col overflow-hidden">
      <header className="relative flex h-11 shrink-0 items-center justify-between border-b border-line px-4">
        <p className="font-semibold tracking-tight">
          AgentEval Studio
          <span className="ml-3 font-normal text-dim">evaluation, observability and optimization for coding agents</span>
        </p>
        <Readiness />
      </header>
      <div className="min-h-0 flex-1">
        <ExperimentsPage />
      </div>
    </div>
  )
}
