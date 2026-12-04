import type { Agent, Dataset } from './api'
import { FIELD } from '../../shared/forms'
import { Button } from '../../shared/ui'
import { KindLabel } from '../../shared/agents'

const SETUP_COMMANDS = [
  'uv run aes seed',
  'uv run aes dataset import demo/tasks --name demo',
  'uv run aes dataset freeze demo',
]

type ExperimentSetupProps = { onClose: () => void }

export function ExperimentSetup({ onClose }: ExperimentSetupProps) {
  return (
    <section className="max-w-xl px-8 py-6" aria-labelledby="setup-heading">
      <h2 id="setup-heading" className="text-[22px] font-semibold tracking-tight">
        Nothing to run yet
      </h2>
      <p className="mt-2 text-muted">
        An experiment needs a frozen dataset and at least one agent. From the repository root:
      </p>
      <pre className="mt-3 overflow-x-auto border border-line bg-panel p-3 font-mono text-[12px] leading-6">
        {SETUP_COMMANDS.join('\n')}
      </pre>
      <Button className="mt-4" onClick={onClose}>
        Close
      </Button>
    </section>
  )
}

type ExperimentNameProps = { name: string; setName: (value: string) => void }

export function ExperimentName({ name, setName }: ExperimentNameProps) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-muted">Name</span>
      <input
        className={FIELD}
        value={name}
        onChange={(event) => setName(event.target.value)}
        placeholder="baseline-2026-12-03"
        maxLength={120}
        pattern="[\w .:\-]+"
        title="Letters, digits, spaces and . : - _"
        required
        autoFocus
      />
    </label>
  )
}

type DatasetChoiceProps = { datasets: Dataset[]; datasetId: string; setDatasetId: (value: string) => void }

export function DatasetChoice({ datasets, datasetId, setDatasetId }: DatasetChoiceProps) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-muted">Frozen dataset</span>
      <select className={FIELD} value={datasetId} onChange={(event) => setDatasetId(event.target.value)}>
        {datasets.map((item) => (
          <option key={item.id} value={item.id}>
            {item.name} v{item.version} · {item.task_count} task{item.task_count === 1 ? '' : 's'}
          </option>
        ))}
      </select>
    </label>
  )
}

type AgentChoicesProps = { agents: Agent[]; agentIds: string[]; toggleAgent: (id: string) => void }

export function AgentChoices({ agents, agentIds, toggleAgent }: AgentChoicesProps) {
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="mb-1.5 text-muted">Agents</legend>
      {agents.map((agent) => (
        <label key={agent.id} className="flex cursor-pointer items-center gap-2.5 py-0.5">
          <input
            type="checkbox"
            className="size-3.5 accent-(--color-accent)"
            checked={agentIds.includes(agent.id)}
            onChange={() => toggleAgent(agent.id)}
          />
          <span>{agent.name}</span>
          <KindLabel kind={agent.kind} />
          <span className="font-mono text-[11px] text-muted">
            {agent.verification}
          </span>
        </label>
      ))}
    </fieldset>
  )
}

type AttemptsFieldProps = { attempts: number; setAttempts: (value: number) => void }

export function AttemptsField({ attempts, setAttempts }: AttemptsFieldProps) {
  return (
    <label className="flex w-40 flex-col gap-1.5">
      <span className="text-muted">Attempts per task</span>
      <input
        type="number"
        className={`${FIELD} font-mono`}
        min={1}
        max={10}
        value={attempts}
        onChange={(event) => setAttempts(Math.min(10, Math.max(1, Number(event.target.value) || 1)))}
      />
    </label>
  )
}

type AttemptCountProps = { total: number }

export function AttemptCount({ total }: AttemptCountProps) {
  return (
    <p className="text-muted">
      {total > 0 ? (
        <>
          This will run <span className="font-mono text-ink">{total}</span> attempt{total === 1 ? '' : 's'}.
        </>
      ) : (
        'Choose at least one agent.'
      )}
    </p>
  )
}
