// The experiments page: owns data loading and actions; the pieces it renders stay presentational.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, errorMessage } from './api'
import type { Experiment, ExperimentSummary } from './api'
import { ExperimentDetail } from './ExperimentDetail'
import { NewExperimentForm } from './NewExperimentForm'
import { Button, Notice, StateBadge } from './ui'

const SELECTED_PARAM = 'experiment'

/** The selected experiment lives in the URL, so a view can be shared and survives a reload. */
function useSelectedExperiment(): [string | null, (id: string | null) => void] {
  const [selected, setSelected] = useState<string | null>(() =>
    new URLSearchParams(window.location.search).get(SELECTED_PARAM),
  )
  function select(id: string | null): void {
    const url = new URL(window.location.href)
    if (id) {
      url.searchParams.set(SELECTED_PARAM, id)
    } else {
      url.searchParams.delete(SELECTED_PARAM)
    }
    window.history.replaceState(null, '', url)
    setSelected(id)
  }
  return [selected, select]
}

type ExperimentListProps = {
  experiments: ExperimentSummary[]
  selectedId: string | null
  onSelect: (id: string) => void
}

function ExperimentList({ experiments, selectedId, onSelect }: ExperimentListProps) {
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

export function ExperimentsPage() {
  const queryClient = useQueryClient()
  const [selectedId, select] = useSelectedExperiment()
  const [isCreating, setIsCreating] = useState(false)

  const experiments = useQuery({ queryKey: ['experiments'], queryFn: api.experiments, refetchInterval: 4000 })
  const detail = useQuery({
    queryKey: ['experiment', selectedId],
    queryFn: () => api.experiment(selectedId ?? ''),
    enabled: selectedId !== null,
    refetchInterval: (query) => (query.state.data?.state === 'running' ? 1500 : false),
  })
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: api.datasets, enabled: isCreating })
  const agents = useQuery({ queryKey: ['agents'], queryFn: api.agents, enabled: isCreating })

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
  const actionError = start.error ?? cancel.error

  function openForm(): void {
    create.reset()
    setIsCreating(true)
  }

  function renderList() {
    if (experiments.isPending) {
      return <p className="px-4 py-2 text-muted">Loading…</p>
    }
    if (experiments.isError) {
      return (
        <div className="px-4 py-2">
          <Notice tone="error">{errorMessage(experiments.error)}</Notice>
        </div>
      )
    }
    if (experiments.data.items.length === 0) {
      return <p className="px-4 py-2 text-muted">No experiments yet. Create the first one.</p>
    }
    return (
      <ExperimentList
        experiments={experiments.data.items}
        selectedId={isCreating ? null : selectedId}
        onSelect={(id) => {
          setIsCreating(false)
          start.reset()
          cancel.reset()
          select(id)
        }}
      />
    )
  }

  function renderMain() {
    if (isCreating) {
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
    if (selectedId === null) {
      return (
        <section className="max-w-xl px-8 py-6">
          <h2 className="text-[22px] font-semibold tracking-tight">Pick an experiment</h2>
          <p className="mt-2 text-muted">
            An experiment runs every chosen agent on every task of one frozen dataset, several times, and keeps the
            evidence behind each score.
          </p>
        </section>
      )
    }
    if (detail.isPending) {
      return <p className="px-8 py-6 text-muted">Loading…</p>
    }
    if (detail.isError) {
      return (
        <div className="px-8 py-6">
          <Notice tone="error">{errorMessage(detail.error)}</Notice>
        </div>
      )
    }
    return (
      <ExperimentDetail
        experiment={detail.data}
        isBusy={start.isPending || cancel.isPending}
        error={actionError ? errorMessage(actionError) : null}
        onStart={() => start.mutate(detail.data.id)}
        onCancel={() => cancel.mutate(detail.data.id)}
      />
    )
  }

  return (
    <div className="grid h-full grid-cols-[300px_minmax(0,1fr)]">
      <aside className="flex min-h-0 flex-col border-r border-line bg-panel">
        <div className="flex items-center justify-between px-4 py-3">
          <h1 className="font-medium">Experiments</h1>
          <Button onClick={openForm}>New</Button>
        </div>
        <nav aria-label="Experiments" className="relative min-h-0 flex-1 overflow-y-auto">
          {renderList()}
        </nav>
      </aside>
      <main className="relative min-h-0 overflow-y-auto">{renderMain()}</main>
    </div>
  )
}
