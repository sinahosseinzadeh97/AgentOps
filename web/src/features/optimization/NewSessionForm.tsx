// Open a session: an agent, a frozen dataset, the baseline instruction file, and the limits that cannot
// be raised afterwards. Opening queues the baseline's development trials, so the limits are checked here.
import { useState } from 'react'
import type { FormEvent } from 'react'
import { MAX_FILE_CHARACTERS } from './api'
import type { Agent, Dataset, SessionCreate } from './api'
import { KindLabel } from '../../shared/agents'
import { FIELD, FormActions, SLUG_HINT } from '../../shared/forms'
import { Button } from '../../shared/ui'

export type NewSession = { body: Omit<SessionCreate, 'baseline_bundle_id'>; bundleName: string; content: string }

type NewSessionFormProps = {
  agents: Agent[]
  datasets: Dataset[]
  isSubmitting: boolean
  error: string | null
  onSubmit: (input: NewSession) => void
  onClose: () => void
}

type NumberFieldProps = { label: string; value: string; onChange: (value: string) => void; hint: string; required?: boolean; step?: string }

function NumberField({ label, value, onChange, hint, required = true, step = '1' }: NumberFieldProps) {
  return (
    <label className="flex flex-1 flex-col gap-1.5">
      <span className="text-muted">{label}</span>
      <input className={`${FIELD} font-mono`} type="number" min={step === '1' ? 1 : 0} step={step} value={value}
        onChange={(event) => onChange(event.target.value)} required={required} />
      <span className="text-[12px] text-dim">{hint}</span>
    </label>
  )
}

export function NewSessionForm({ agents: every, datasets, isSubmitting, error, onSubmit, onClose }: NewSessionFormProps) {
  const agents = every.filter((agent) => agent.takes_instructions) // the others have no file to optimize
  const frozen = datasets.filter((dataset) => dataset.state === 'frozen')
  const [name, setName] = useState('')
  const [person, setPerson] = useState('')
  const [agentId, setAgentId] = useState(agents[0]?.id ?? '')
  const [datasetId, setDatasetId] = useState(frozen[0]?.id ?? '')
  const [bundleName, setBundleName] = useState('')
  const [content, setContent] = useState('')
  const [iterations, setIterations] = useState('3')
  const [attempts, setAttempts] = useState('1')
  const [budget, setBudget] = useState('60')
  const [cost, setCost] = useState('')
  const agent = agents.find((item) => item.id === agentId)
  const canSubmit = [name, person, agentId, datasetId, bundleName, content].every((value) => value.trim() !== '') && !isSubmitting

  function handleSubmit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault()
    onSubmit({
      body: {
        name: name.trim(), created_by: person.trim(), agent_config_id: agentId, dataset_version_id: datasetId,
        attempts_per_task: Number(attempts), max_iterations: Number(iterations), attempt_budget: Number(budget),
        cost_budget_usd: cost.trim() === '' ? null : cost.trim(),
      },
      bundleName: bundleName.trim(),
      content,
    })
  }

  if (agents.length === 0 || frozen.length === 0) {
    return (
      <section className="max-w-xl px-8 py-6">
        <h2 className="text-[22px] font-semibold tracking-tight">Nothing to optimize yet</h2>
        <p className="mt-2 text-muted">
          A session needs a frozen dataset and an agent that reads an instruction file. <span className="font-mono">uv run aes seed</span>{' '}
          records the simulated one; a dataset is frozen under Datasets.
        </p>
        <Button className="mt-4" onClick={onClose}>Close</Button>
      </section>
    )
  }

  return (
    <form className="flex max-w-2xl flex-col gap-5 px-8 py-6" onSubmit={handleSubmit} aria-labelledby="new-session-heading">
      <h2 id="new-session-heading" className="text-[22px] font-semibold tracking-tight">New optimization session</h2>
      <p className="text-muted">
        The baseline file is the first champion. Its development trials are queued when the session opens. Held-out
        tasks stay sealed until the gate accepts a candidate.
      </p>
      <div className="flex gap-4">
        <label className="flex flex-1 flex-col gap-1.5">
          <span className="text-muted">Session name</span>
          <input className={FIELD} value={name} onChange={(event) => setName(event.target.value)} pattern="[a-z0-9][a-z0-9._\-]{0,59}" title={SLUG_HINT} required autoFocus />
          <span className="text-[12px] text-dim">{SLUG_HINT}</span>
        </label>
        <label className="flex flex-1 flex-col gap-1.5">
          <span className="text-muted">Your name</span>
          <input className={FIELD} value={person} maxLength={80} onChange={(event) => setPerson(event.target.value)} required />
          <span className="text-[12px] text-dim">recorded as who opened the session</span>
        </label>
      </div>
      <label className="flex flex-col gap-1.5">
        <span className="text-muted">Agent</span>
        <select className={FIELD} value={agentId} onChange={(event) => setAgentId(event.target.value)}>
          {agents.map((item) => <option key={item.id} value={item.id}>{item.name} ({item.kind})</option>)}
        </select>
        {agent && (
          <span className="text-[12px] text-dim">
            <KindLabel kind={agent.kind} /> {agent.kind === 'real'
              ? 'calls a model: a cost budget is required.'
              : 'calls no model. A session with it shows that the loop works, and nothing about a real agent.'}
            {' '}Only agents that read an instruction file are listed.
          </span>
        )}
      </label>
      <label className="flex flex-col gap-1.5">
        <span className="text-muted">Frozen dataset</span>
        <select className={FIELD} value={datasetId} onChange={(event) => setDatasetId(event.target.value)}>
          {frozen.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name} v{item.version} · {Object.entries(item.splits).map(([split, count]) => `${count} ${split}`).join(', ')}
            </option>
          ))}
        </select>
      </label>
      <label className="flex flex-col gap-1.5">
        <span className="text-muted">Bundle name</span>
        <input className={FIELD} value={bundleName} onChange={(event) => setBundleName(event.target.value)} pattern="[a-z0-9][a-z0-9._\-]{0,79}" title={SLUG_HINT} required />
        <span className="text-[12px] text-dim">every candidate of this session becomes the next version under this name</span>
      </label>
      <label className="flex flex-col gap-1.5">
        <span className="text-muted">Baseline instruction file</span>
        <textarea className={`${FIELD} h-40 font-mono text-[12px]`} value={content} maxLength={MAX_FILE_CHARACTERS}
          onChange={(event) => setContent(event.target.value)} spellCheck={false} required />
      </label>
      <div className="flex flex-wrap gap-4">
        <NumberField label="Attempts per task" value={attempts} onChange={setAttempts} hint="1 to 10" />
        <NumberField label="Iterations" value={iterations} onChange={setIterations} hint="candidates that may be evaluated" />
        <NumberField label="Attempt budget" value={budget} onChange={setBudget} hint="trials in all, baseline and held-out included" />
        <NumberField label="Cost budget, USD" value={cost} onChange={setCost} required={agent?.kind === 'real'} step="0.01"
          hint="optional unless the agent calls a model" />
      </div>
      <FormActions error={error} label="Open and queue the baseline" disabled={!canSubmit} onClose={onClose} />
    </form>
  )
}
