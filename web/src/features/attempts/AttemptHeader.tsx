import type { AttemptDetail } from './api'
import { KindLabel } from '../../shared/agents'
import { openExperiment } from '../../shared/navigation'
import { Flag, Notice, StateBadge, Unavailable } from '../../shared/ui'

type Phase = NonNullable<AttemptDetail['network_phases']>['setup']

/** One phase's policy, with what was opened beside it. */
function phase(name: string, { policy, hosts, model_host }: Phase): string {
  const opened = model_host ? [...hosts, "the model's host, chosen by Harbor"] : hosts
  return `${name} ${policy}${opened.length > 0 ? ` + ${opened.join(', ')}` : ''}`
}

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
      <p className="text-muted">
        phases: {attempt.network_phases
          ? [phase('setup', attempt.network_phases.setup), phase('agent', attempt.network_phases.agent), phase('verifier', attempt.network_phases.verifier)].join(' · ')
          : <Unavailable reason="not recorded for this attempt; until 2026-12-06 the policy covered the agent's phase only" />}
        {' · '}agent version: {attempt.agent_version ?? <Unavailable reason="the agent's version was not recorded" />}
        {attempt.agent.kind === 'real' && <>{' '}{attempt.agent.version ? `(pinned ${attempt.agent.version})` : <Flag>not pinned</Flag>}</>}
        {attempt.agent_version_logged !== null && attempt.agent_version_logged !== attempt.agent_version
          && <>{' '}<Flag>its own log says {attempt.agent_version_logged}</Flag></>}
      </p>
      {attempt.agent.kind !== 'real' && <Notice>Deterministic reference execution: this agent calls no model.</Notice>}
    </header>
  )
}
