import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './api'
import type { Dataset, DatasetDetailData } from './api'
import { errorMessage } from '../../shared/api'
import { useSelection } from '../../shared/navigation'
import { EmptyDetail, FeatureLayout, ListItem, QueryContent } from '../../shared/layout'
import { Button, StateBadge } from '../../shared/ui'
import { DatasetDetail } from './DatasetDetail'
import { NewDatasetForm } from './NewDatasetForm'

type DatasetListProps = { items: Dataset[]; selectedId: string | null; onSelect: (id: string) => void }

function DatasetList({ items, selectedId, onSelect }: DatasetListProps) {
  if (items.length === 0) return <p className="px-4 py-2 text-muted">No datasets yet. Create the first one.</p>
  return (
    <ul>
      {items.map((dataset) => (
        <ListItem key={dataset.id} selected={selectedId === dataset.id} onSelect={() => onSelect(dataset.id)}>
          <span className="min-w-0">
            <span className="block truncate font-medium">
              {dataset.name} <span className="font-mono">v{dataset.version}</span>
            </span>
            <span className="block font-mono text-[11px] text-muted">
              {Object.entries(dataset.splits)
                .map(([split, count]) => `${count} ${split}`)
                .join(' · ')}
            </span>
          </span>
          <StateBadge state={dataset.state} />
        </ListItem>
      ))}
    </ul>
  )
}

function useDatasetPage() {
  const queryClient = useQueryClient()
  const [selectedId, select] = useSelection('datasets')
  const [isCreating, setIsCreating] = useState(false)
  const datasets = useQuery({ queryKey: ['datasets'], queryFn: api.datasets })
  const detail = useQuery({
    queryKey: ['dataset', selectedId],
    queryFn: () => api.dataset(selectedId ?? ''),
    enabled: selectedId !== null,
  })
  const tasks = useQuery({ queryKey: ['tasks'], queryFn: api.tasks, enabled: isCreating })
  function accept(dataset: DatasetDetailData): void {
    queryClient.setQueryData(['dataset', dataset.id], dataset)
    void queryClient.invalidateQueries({ queryKey: ['datasets'] })
  }
  const create = useMutation({
    mutationFn: api.createDataset,
    onSuccess: (dataset) => {
      accept(dataset)
      setIsCreating(false)
      freeze.reset()
      select(dataset.id)
    },
  })
  const freeze = useMutation({ mutationFn: api.freezeDataset, onSuccess: accept })
  return { selectedId, select, isCreating, setIsCreating, datasets, detail, tasks, create, freeze }
}

type DatasetContentProps = { page: ReturnType<typeof useDatasetPage> }

function DatasetContent({ page }: DatasetContentProps) {
  return page.isCreating ? (
    <QueryContent query={page.tasks} loading="Loading task versions…">
      {(data) => (
        <NewDatasetForm
          tasks={data.items}
          isSubmitting={page.create.isPending}
          error={page.create.error ? errorMessage(page.create.error) : null}
          onSubmit={(body) => page.create.mutate(body)}
          onClose={() => page.setIsCreating(false)}
        />
      )}
    </QueryContent>
  ) : page.selectedId === null ? (
    <EmptyDetail title="Pick a dataset">
      Create a dataset from task versions, then validate it before freezing.
    </EmptyDetail>
  ) : (
    <QueryContent query={page.detail}>
      {(dataset) => (
        <DatasetDetail
          dataset={dataset}
          isBusy={page.freeze.isPending}
          error={page.freeze.error && page.freeze.variables === dataset.id ? errorMessage(page.freeze.error) : null}
          onFreeze={() => page.freeze.mutate(dataset.id)}
        />
      )}
    </QueryContent>
  )
}

export function DatasetsPage() {
  const page = useDatasetPage()
  return (
    <FeatureLayout
      title="Datasets"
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
        <QueryContent query={page.datasets} placement="list">
          {(data) => (
            <DatasetList
              items={data.items}
              selectedId={page.isCreating ? null : page.selectedId}
              onSelect={(id) => {
                page.setIsCreating(false)
                page.freeze.reset()
                page.select(id)
              }}
            />
          )}
        </QueryContent>
      }
    >
      <DatasetContent page={page} />
    </FeatureLayout>
  )
}
