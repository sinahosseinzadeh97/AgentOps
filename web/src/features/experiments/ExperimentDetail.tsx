// One experiment: a comparison of its agents, then every attempt with its evidence.
import type { components } from '../../api-types'
import type { Experiment } from './api'
import { AgentComparison } from './AgentComparison'
import { ExperimentAttempts } from './ExperimentAttempts'
import { Button, Notice, StateBadge } from '../../shared/ui'

type ExperimentDetailProps = {
  experiment: Experiment
  events: Record<string, components['schemas']['EventOut']>
  isBusy: boolean
  error: string | null
  onStart: () => void
  onCancel: () => void
}

function ExperimentHeader({ experiment, isBusy, onStart, onCancel }: Omit<ExperimentDetailProps, 'error' | 'events'>) {
  const duration = experiment.started_at && experiment.finished_at
    ? `${((Date.parse(experiment.finished_at) - Date.parse(experiment.started_at)) / 1000).toFixed(1)}s` : null
  return (
    <header className="flex items-start justify-between gap-6">
      <div>
        <div className="flex items-center gap-3">
          <h2 className="text-[22px] font-semibold tracking-tight">{experiment.name}</h2>
          <StateBadge state={experiment.state} />
        </div>
        <p className="mt-1 text-muted">
          <span className="font-mono text-ink">{experiment.dataset_name} v{experiment.dataset_version}</span>
          {' · '}{experiment.attempts_per_task} attempt{experiment.attempts_per_task === 1 ? '' : 's'} per task
          {duration && ` · ran for ${duration}`}
        </p>
      </div>
      <div className="flex shrink-0 gap-2">
        {experiment.state === 'draft' && <Button variant="primary" onClick={onStart} disabled={isBusy}>Start</Button>}
        {(experiment.state === 'draft' || experiment.state === 'running') && <Button variant="danger" onClick={onCancel} disabled={isBusy}>Cancel</Button>}
      </div>
    </header>
  )
}

export function ExperimentDetail({ experiment, events, isBusy, error, onStart, onCancel }: ExperimentDetailProps) {
  return (
    <article className="flex flex-col gap-8 px-8 py-6">
      <ExperimentHeader experiment={experiment} isBusy={isBusy} onStart={onStart} onCancel={onCancel} />
      {error && <Notice tone="error">{error}</Notice>}
      {experiment.runs.some((run) => run.agent.kind !== 'real') && <Notice>
        Deterministic reference executions: agents marked reference or simulated call no model. Their results verify
        the pipeline, not an agent.
      </Notice>}
      <AgentComparison runs={experiment.runs} />
      <ExperimentAttempts experiment={experiment} events={events} />
    </article>
  )
}
