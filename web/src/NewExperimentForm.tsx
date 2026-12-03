// Create a draft experiment: one frozen dataset, one or more agents, a number of attempts.
import { useState } from 'react'
import type { FormEvent } from 'react'
import type { Agent, Dataset, ExperimentCreate } from './api'
import { Button, Notice } from './ui'

type NewExperimentFormProps = {
  datasets: Dataset[]
  agents: Agent[]
  isSubmitting: boolean
  error: string | null
  onSubmit: (body: ExperimentCreate) => void
  onClose: () => void
}

const FIELD = 'w-full rounded-sm border border-line bg-canvas px-2.5 py-1.5 text-ink placeholder:text-dim'
const SETUP_COMMANDS = [
  'uv run aes seed',
  'uv run aes dataset import demo/tasks --name demo',
  'uv run aes dataset freeze demo',
]

export function NewExperimentForm({ datasets, agents, isSubmitting, error, onSubmit, onClose }: NewExperimentFormProps) {
  const [name, setName] = useState('')
  const [datasetId, setDatasetId] = useState(datasets[0]?.id ?? '')
  const [agentIds, setAgentIds] = useState<string[]>([])
  const [attempts, setAttempts] = useState(2)

  if (datasets.length === 0 || agents.length === 0) {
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

  const dataset = datasets.find((item) => item.id === datasetId)
  const total = (dataset?.task_count ?? 0) * agentIds.length * attempts
  const canSubmit = name.trim() !== '' && datasetId !== '' && agentIds.length > 0 && !isSubmitting

  function toggleAgent(id: string): void {
    setAgentIds((current) => (current.includes(id) ? current.filter((item) => item !== id) : [...current, id]))
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault()
    onSubmit({ name: name.trim(), dataset_version_id: datasetId, agent_config_ids: agentIds, attempts_per_task: attempts })
  }

  return (
    <form className="flex max-w-xl flex-col gap-5 px-8 py-6" onSubmit={handleSubmit} aria-labelledby="new-heading">
      <h2 id="new-heading" className="text-[22px] font-semibold tracking-tight">
        New experiment
      </h2>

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
            <span className="font-mono text-[11px] text-muted">
              {agent.kind} · {agent.verification}
            </span>
          </label>
        ))}
      </fieldset>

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

      <p className="text-muted">
        {total > 0 ? (
          <>
            This will run <span className="font-mono text-ink">{total}</span> attempt{total === 1 ? '' : 's'}.
          </>
        ) : (
          'Choose at least one agent.'
        )}
      </p>

      {error && <Notice tone="error">{error}</Notice>}

      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={!canSubmit}>
          Create draft
        </Button>
        <Button onClick={onClose}>Cancel</Button>
      </div>
    </form>
  )
}
