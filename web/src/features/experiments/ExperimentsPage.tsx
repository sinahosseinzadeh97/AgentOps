// The experiments page: owns data loading and actions; the pieces it renders stay presentational.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './api'
import { api as datasetsApi } from '../datasets/api'
import { errorMessage } from '../../shared/api'
import { useSelection } from '../../shared/navigation'
import type { Experiment, ExperimentSummary } from './api'
import { ExperimentDetail } from './ExperimentDetail'
import { NewExperimentForm } from './NewExperimentForm'
import { useExperimentEvents } from './live'
import { Button, Notice, StateBadge } from '../../shared/ui'
import { EmptyDetail, FeatureLayout, QueryContent } from '../../shared/layout'

type ExperimentListProps = {
  experiments: ExperimentSummary[]
  selectedId: string | null
  onSelect: (id: string) => void
}

function ExperimentList({ experiments, selectedId, onSelect }: ExperimentListProps) {
  if (experiments.length === 0) return <p className="px-4 py-2 text-muted">No experiments yet. Create the first one.</p>
  return (
    <ul>
      {experiments.map((experiment) => {
        const isSelected = experiment.id === selectedId
        return (
          <li key={experiment.id}>
            <button
              type="button"
              aria-current={isSelected ? 'true' : undefined}
              onClick={() => onSelect(experiment.id)}
              className={`flex w-full items-center justify-between gap-3 border-l-2 px-4 py-2 text-left transition-colors duration-150 hover:bg-raised ${
                isSelected ? 'border-accent bg-raised' : 'border-transparent'
              }`}
            >
              <span className="min-w-0">
                <span className="block truncate font-medium">{experiment.name}</span>
                <span className="block font-mono text-[11px] text-muted">
                  {experiment.dataset_name} v{experiment.dataset_version} ·{' '}
                  {new Date(experiment.created_at).toLocaleString()}
                </span>
              </span>
              <StateBadge state={experiment.state} />
            </button>
          </li>
        )
      })}
    </ul>
  )
}

function useExperimentPage() {
  const queryClient = useQueryClient()
  const [selectedId, select] = useSelection('experiments')
  const [isCreating, setIsCreating] = useState(false)

  const experiments = useQuery({ queryKey: ['experiments'], queryFn: api.experiments, refetchInterval: 4000 })
  const detail = useQuery({
    queryKey: ['experiment', selectedId],
    queryFn: () => api.experiment(selectedId ?? ''),
    enabled: selectedId !== null,
    refetchInterval: (query) => (query.state.data?.state === 'running' ? 1500 : false),
  })
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: datasetsApi.datasets, enabled: isCreating })
  const agents = useQuery({ queryKey: ['agents'], queryFn: api.agents, enabled: isCreating })
  const events = useExperimentEvents(selectedId ?? '', detail.data?.state === 'running')

  function accept(experiment: Experiment): void {
    queryClient.setQueryData(['experiment', experiment.id], experiment)
    void queryClient.invalidateQueries({ queryKey: ['experiments'] })
  }
  const create = useMutation({
    mutationFn: api.createExperiment,
    onSuccess: (experiment) => {
      accept(experiment)
      setIsCreating(false)
      select(experiment.id)
    },
  })
  const start = useMutation({ mutationFn: api.startExperiment, onSuccess: accept })
  const cancel = useMutation({ mutationFn: api.cancelExperiment, onSuccess: accept })
  return { selectedId, select, isCreating, setIsCreating, experiments, detail, datasets, agents, create, start, cancel, events }
}

type ExperimentPageProps = { page: ReturnType<typeof useExperimentPage> }

function ExperimentFormContent({ page }: ExperimentPageProps) {
  const { datasets, agents, create, setIsCreating } = page
  if (datasets.isPending || agents.isPending) {
    return <p className="px-8 py-6 text-muted">Loading datasets and agents…</p>
  }
  if (datasets.isError || agents.isError) {
    return (
      <div className="px-8 py-6">
        <Notice tone="error">{errorMessage(datasets.error ?? agents.error)}</Notice>
      </div>
    )
  }
  return (
    <NewExperimentForm
      datasets={datasets.data.items.filter((dataset) => dataset.state === 'frozen')}
      agents={agents.data.items}
      isSubmitting={create.isPending}
      error={create.error ? errorMessage(create.error) : null}
      onSubmit={(body) => create.mutate(body)}
      onClose={() => setIsCreating(false)}
    />
  )
}

function ExperimentContent({ page }: ExperimentPageProps) {
  const { selectedId, isCreating, detail, start, cancel } = page
  const actionError = start.error ?? cancel.error
  if (isCreating) return <ExperimentFormContent page={page} />
  if (selectedId === null)
    return (
      <EmptyDetail title="Pick an experiment">
        An experiment runs every chosen agent on every task of one frozen dataset, several times, and keeps the evidence
        behind each score.
      </EmptyDetail>
    )
  return (
    <QueryContent query={detail}>
      {(experiment) => (
        <ExperimentDetail
          experiment={experiment}
          events={page.events}
          isBusy={start.isPending || cancel.isPending}
          error={actionError ? errorMessage(actionError) : null}
          onStart={() => start.mutate(experiment.id)}
          onCancel={() => cancel.mutate(experiment.id)}
        />
      )}
    </QueryContent>
  )
}

export function ExperimentsPage() {
  const page = useExperimentPage()
  return (
    <FeatureLayout
      title="Experiments"
      action={
        <Button
          onClick={() => {
            page.create.reset()
            page.setIsCreating(true)
          }}
        >
          New
        </Button>
      }
      list={
        <QueryContent query={page.experiments} placement="list">
          {(data) => (
            <ExperimentList
              experiments={data.items}
              selectedId={page.isCreating ? null : page.selectedId}
              onSelect={(id) => {
                page.setIsCreating(false)
                page.start.reset()
                page.cancel.reset()
                page.select(id)
              }}
            />
          )}
        </QueryContent>
      }
    >
      <ExperimentContent page={page} />
    </FeatureLayout>
  )
}
