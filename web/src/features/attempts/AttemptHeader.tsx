import type { AttemptDetail } from './api'
import { KindLabel } from '../../shared/agents'
import { openExperiment } from '../../shared/navigation'
import { Notice, StateBadge, Unavailable } from '../../shared/ui'

export function AttemptHeader({ attempt }: { attempt: AttemptDetail }) {
  return (
    <header className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-[22px] font-semibold tracking-tight">{attempt.task_key}</h1>
        <StateBadge state={attempt.state} />
      </div>
      <p>{attempt.agent.name}<KindLabel kind={attempt.agent.kind} /></p>
      <p className="text-muted">
        <button type="button" className="text-accent hover:underline" onClick={() => openExperiment(attempt.experiment_id)}>{attempt.experiment_name}</button>
        {' · '}attempt {attempt.attempt_no}{attempt.try_no > 0 && ` · try ${attempt.try_no + 1}`}
        {' · '}network: {attempt.network_enforcement ?? <Unavailable reason="network enforcement not recorded" />}
      </p>
      {attempt.agent.kind !== 'real' && <Notice>Deterministic reference execution: this agent calls no model.</Notice>}
    </header>
  )
}
