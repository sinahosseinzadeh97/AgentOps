// Create a draft experiment: one frozen dataset, one or more agents, a number of attempts.
import { useState } from 'react'
import type { FormEvent } from 'react'
import type { Agent, Dataset, ExperimentCreate } from './api'
import { FormActions } from '../../shared/forms'
import {
  AttemptCount,
  AgentChoices,
  AttemptsField,
  DatasetChoice,
  ExperimentName,
  ExperimentSetup,
} from './ExperimentFormFields'

type NewExperimentFormProps = {
  datasets: Dataset[]
  agents: Agent[]
  isSubmitting: boolean
  error: string | null
  onSubmit: (body: ExperimentCreate) => void
  onClose: () => void
}

export function NewExperimentForm({
  datasets,
  agents,
  isSubmitting,
  error,
  onSubmit,
  onClose,
}: NewExperimentFormProps) {
  const [name, setName] = useState('')
  const [datasetId, setDatasetId] = useState(datasets[0]?.id ?? '')
  const [agentIds, setAgentIds] = useState<string[]>([])
  const [attempts, setAttempts] = useState(2)

  if (datasets.length === 0 || agents.length === 0) return <ExperimentSetup onClose={onClose} />

  const dataset = datasets.find((item) => item.id === datasetId)
  const total = (dataset?.task_count ?? 0) * agentIds.length * attempts
  const canSubmit = name.trim() !== '' && datasetId !== '' && agentIds.length > 0 && !isSubmitting

  function toggleAgent(id: string): void {
    setAgentIds((current) => (current.includes(id) ? current.filter((item) => item !== id) : [...current, id]))
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault()
    onSubmit({
      name: name.trim(),
      dataset_version_id: datasetId,
      agent_config_ids: agentIds,
      attempts_per_task: attempts,
    })
  }

  return (
    <form className="flex max-w-xl flex-col gap-5 px-8 py-6" onSubmit={handleSubmit} aria-labelledby="new-heading">
      <h2 id="new-heading" className="text-[22px] font-semibold tracking-tight">
        New experiment
      </h2>

      <ExperimentName name={name} setName={setName} />
      <DatasetChoice datasets={datasets} datasetId={datasetId} setDatasetId={setDatasetId} />
      <AgentChoices agents={agents} agentIds={agentIds} toggleAgent={toggleAgent} />
      <AttemptsField attempts={attempts} setAttempts={setAttempts} />
      <AttemptCount total={total} />

      <FormActions error={error} label="Create draft" disabled={!canSubmit} onClose={onClose} />
    </form>
  )
}
