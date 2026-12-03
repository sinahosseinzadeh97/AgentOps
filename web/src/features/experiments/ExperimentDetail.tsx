// One experiment: a comparison of its agents, then every attempt with the evidence behind it.
import type { Attempt, Experiment, Run } from './api'
import { Button, Notice, Score, StateBadge, Unavailable } from '../../shared/ui'

const KIND_LABEL: Record<string, string> = { reference: 'reference', simulated: 'simulated', real: 'model' }

function seconds(start: string | null | undefined, end: string | null | undefined): string | null {
  if (!start || !end) {
    return null
  }
  return `${((Date.parse(end) - Date.parse(start)) / 1000).toFixed(1)}s`
}

type AttemptSquareProps = { attempt: Attempt }

/** One attempt as a square: filled when solved, struck through when not, hollow until graded. */
function AttemptSquare({ attempt }: AttemptSquareProps) {
  const outcome = attempt.solved === null ? attempt.state.replace('_', ' ') : attempt.solved ? 'solved' : 'not solved'
  const label = `${attempt.task_key} attempt ${attempt.attempt_no}: ${outcome}`
  const tone =
    attempt.solved === true
      ? 'border-ok bg-ok'
      : attempt.solved === false
        ? 'border-bad bg-[linear-gradient(135deg,transparent_45%,var(--color-bad)_45%,var(--color-bad)_55%,transparent_55%)]'
        : 'border-dashed border-dim'
  return (
    <li className={`size-3 rounded-[2px] border ${tone}`} title={label}>
      <span className="sr-only">{label}</span>
    </li>
  )
}

type AgentRowProps = { run: Run }

function AgentRow({ run }: AgentRowProps) {
  const rate =
    run.solved_rate === null || run.solved_rate === undefined ? null : `${Math.round(run.solved_rate * 100)}%`
  return (
    <tr className="border-t border-line">
      <th scope="row" className="py-2 pr-4 text-left font-medium">
        {run.agent.name}
        <span className="ml-2 font-mono text-[11px] font-normal text-muted">
          {KIND_LABEL[run.agent.kind] ?? run.agent.kind}
        </span>
      </th>
      <td className="py-2 pr-4 font-mono text-[15px]">
        {run.graded > 0 ? (
          <>
            {run.solved}
            <span className="text-dim">/{run.graded}</span>
          </>
        ) : (
          <Unavailable reason="nothing graded yet" />
        )}
      </td>
      <td className="py-2 pr-4 font-mono">{rate ?? <Unavailable reason="nothing graded yet" />}</td>
      <td className="py-2">
        <ul className="flex flex-wrap gap-1" aria-label={`Attempts by ${run.agent.name}`}>
          {run.attempts.map((attempt) => (
            <AttemptSquare key={attempt.id} attempt={attempt} />
          ))}
        </ul>
      </td>
    </tr>
  )
}

type AttemptRowProps = { agentName: string; attempt: Attempt; evaluators: string[] }

function AttemptRow({ agentName, attempt, evaluators }: AttemptRowProps) {
  return (
    <tr className="border-t border-line hover:bg-panel">
      <td className="py-1.5 pr-4">{agentName}</td>
      <td className="max-w-56 truncate py-1.5 pr-4 font-mono text-[12px] text-muted" title={attempt.task_key}>
        {attempt.task_key}
      </td>
      <td className="py-1.5 pr-4 font-mono">{attempt.attempt_no}</td>
      <td className="py-1.5 pr-4">
        <StateBadge state={attempt.state} />
        {attempt.try_no > 0 && (
          <span className="ml-1.5 font-mono text-[11px] text-warn" title="Tries after an infrastructure failure">
            try {attempt.try_no + 1}
          </span>
        )}
      </td>
      {evaluators.map((evaluator) => (
        <td key={evaluator} className="py-1.5 pr-4 text-center font-mono">
          <Score value={attempt.scores[evaluator]} />
        </td>
      ))}
      <td className="py-1.5 pr-4 font-mono text-[12px] text-muted">
        {attempt.network_enforcement ?? <Unavailable reason="not started" />}
      </td>
      <td className="py-1.5 pr-4 text-right font-mono">
        {attempt.cost_usd ? `$${attempt.cost_usd}` : <Unavailable reason="this agent reports no usage" />}
      </td>
      <td className="py-1.5 text-right font-mono text-muted">
        {seconds(attempt.started_at, attempt.finished_at) ?? <Unavailable reason="not finished" />}
      </td>
    </tr>
  )
}

type ExperimentDetailProps = {
  experiment: Experiment
  isBusy: boolean
  error: string | null
  onStart: () => void
  onCancel: () => void
}

type ExperimentHeaderProps = Omit<ExperimentDetailProps, 'error'>

function ExperimentHeader({ experiment, isBusy, onStart, onCancel }: ExperimentHeaderProps) {
  const duration = seconds(experiment.started_at, experiment.finished_at)
  return (
    <header className="flex items-start justify-between gap-6">
      <div>
        <div className="flex items-center gap-3">
          <h2 className="text-[22px] font-semibold tracking-tight">{experiment.name}</h2>
          <StateBadge state={experiment.state} />
        </div>
        <p className="mt-1 text-muted">
          <span className="font-mono text-ink">
            {experiment.dataset_name} v{experiment.dataset_version}
          </span>
          {' · '}
          {experiment.attempts_per_task} attempt{experiment.attempts_per_task === 1 ? '' : 's'} per task
          {duration && ` · ran for ${duration}`}
        </p>
      </div>
      <div className="flex shrink-0 gap-2">
        {experiment.state === 'draft' && (
          <Button variant="primary" onClick={onStart} disabled={isBusy}>
            Start
          </Button>
        )}
        {(experiment.state === 'draft' || experiment.state === 'running') && (
          <Button variant="danger" onClick={onCancel} disabled={isBusy}>
            Cancel
          </Button>
        )}
      </div>
    </header>
  )
}

type AgentComparisonProps = { experiment: Experiment }

function AgentComparison({ experiment }: AgentComparisonProps) {
  return (
    <section aria-labelledby="agents-heading">
      <h3 id="agents-heading" className="mb-2 text-[13px] font-medium text-muted">
        Agents
      </h3>
      <table className="w-full border-b border-line">
        <thead>
          <tr className="text-left text-[12px] text-dim">
            <th scope="col" className="pb-1.5 pr-4 font-normal">
              Agent
            </th>
            <th scope="col" className="pb-1.5 pr-4 font-normal">
              Solved
            </th>
            <th scope="col" className="pb-1.5 pr-4 font-normal">
              Rate
            </th>
            <th scope="col" className="pb-1.5 font-normal">
              Every attempt
            </th>
          </tr>
        </thead>
        <tbody>
          {experiment.runs.map((run) => (
            <AgentRow key={run.id} run={run} />
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-[12px] text-dim">
        Solved means the primary check and no-regressions both scored full marks (MergeReady-Bench, arXiv 2612.02506).
        Rates are over graded attempts only.
      </p>
    </section>
  )
}

type AttemptHeadProps = { evaluators: string[] }

function AttemptHead({ evaluators }: AttemptHeadProps) {
  return (
    <thead>
      <tr className="text-left text-[12px] text-dim">
        {['Agent', 'Task', '#', 'State'].map((heading) => (
          <th key={heading} scope="col" className="pb-1.5 pr-4 font-normal">
            {heading}
          </th>
        ))}
        {evaluators.map((evaluator) => (
          <th key={evaluator} scope="col" className="pb-1.5 pr-4 text-center font-mono font-normal">
            {evaluator}
          </th>
        ))}
        <th scope="col" className="pb-1.5 pr-4 font-normal">
          Network
        </th>
        <th scope="col" className="pb-1.5 pr-4 text-right font-normal">
          Cost
        </th>
        <th scope="col" className="pb-1.5 text-right font-normal">
          Time
        </th>
      </tr>
    </thead>
  )
}

type AttemptsProps = { experiment: Experiment; evaluators: string[] }

function Attempts({ experiment, evaluators }: AttemptsProps) {
  return (
    <section aria-labelledby="attempts-heading">
      <h3 id="attempts-heading" className="mb-2 text-[13px] font-medium text-muted">
        Attempts
      </h3>
      {/* `relative` makes this the containing block for screen-reader-only text, so the scroll area clips it. */}
      <div className="relative overflow-x-auto">
        <table className="w-full border-b border-line whitespace-nowrap">
          <AttemptHead evaluators={evaluators} />
          <tbody>
            {experiment.runs.flatMap((run) =>
              run.attempts.map((attempt) => (
                <AttemptRow key={attempt.id} agentName={run.agent.name} attempt={attempt} evaluators={evaluators} />
              )),
            )}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export function ExperimentDetail({ experiment, isBusy, error, onStart, onCancel }: ExperimentDetailProps) {
  const firstAttempt = experiment.runs[0]?.attempts[0]
  const evaluators = firstAttempt ? Object.keys(firstAttempt.scores) : []
  const hasNoModel = experiment.runs.some((run) => run.agent.kind !== 'real')
  return (
    <article className="flex flex-col gap-8 px-8 py-6">
      <ExperimentHeader experiment={experiment} isBusy={isBusy} onStart={onStart} onCancel={onCancel} />
      {error && <Notice tone="error">{error}</Notice>}
      {hasNoModel && (
        <Notice>
          Deterministic reference executions: agents marked reference or simulated call no model. Their results verify
          the pipeline, not an agent.
        </Notice>
      )}
      <AgentComparison experiment={experiment} />
      <Attempts experiment={experiment} evaluators={evaluators} />
    </article>
  )
}
