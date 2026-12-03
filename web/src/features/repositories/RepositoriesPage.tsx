import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './api'
import type { RepositorySummary } from './api'
import { errorMessage } from '../../shared/api'
import { useSelection } from '../../shared/navigation'
import { EmptyDetail, FeatureLayout, ListItem, QueryContent } from '../../shared/layout'
import { Button, Unavailable } from '../../shared/ui'
import { ImportRepositoryForm } from './ImportRepositoryForm'
import { RepositoryIntelligence } from './RepositoryIntelligence'

type RepositoryListProps = { items: RepositorySummary[]; selectedId: string | null; onSelect: (id: string) => void }

function RepositoryList({ items, selectedId, onSelect }: RepositoryListProps) {
  if (items.length === 0) return <p className="px-4 py-2 text-muted">No repositories yet. Import the first one.</p>
  return (
    <ul>
      {items.map((repository) => (
        <ListItem key={repository.id} selected={selectedId === repository.id} onSelect={() => onSelect(repository.id)}>
          <span className="min-w-0">
            <span className="block truncate font-medium">{repository.name}</span>
            <span className="block font-mono text-[11px] text-muted">
              {repository.source_kind} ·{' '}
              {repository.head_commit === null ? (
                <Unavailable reason="no commits" />
              ) : (
                repository.head_commit.slice(0, 10)
              )}
            </span>
          </span>
        </ListItem>
      ))}
    </ul>
  )
}

function useRepositoryPage() {
  const queryClient = useQueryClient()
  const [selectedId, select] = useSelection('repositories')
  const [isImporting, setIsImporting] = useState(false)
  const repositories = useQuery({ queryKey: ['repositories'], queryFn: api.repositories })
  const detail = useQuery({
    queryKey: ['repository', selectedId],
    queryFn: () => api.repository(selectedId ?? ''),
    enabled: selectedId !== null,
  })
  const create = useMutation({
    mutationFn: api.importRepository,
    onSuccess: (repository) => {
      queryClient.setQueryData(['repository', repository.id], repository)
      void queryClient.invalidateQueries({ queryKey: ['repositories'] })
      setIsImporting(false)
      select(repository.id)
    },
  })
  return { selectedId, select, isImporting, setIsImporting, repositories, detail, create }
}

export function RepositoriesPage() {
  const { selectedId, select, isImporting, setIsImporting, repositories, detail, create } = useRepositoryPage()
  return (
    <FeatureLayout
      title="Repositories"
      action={
        <Button
          onClick={() => {
            create.reset()
            setIsImporting(true)
          }}
        >
          Import
        </Button>
      }
      list={
        <QueryContent query={repositories} placement="list">
          {(data) => (
            <RepositoryList
              items={data.items}
              selectedId={isImporting ? null : selectedId}
              onSelect={(id) => {
                setIsImporting(false)
                select(id)
              }}
            />
          )}
        </QueryContent>
      }
    >
      {isImporting ? (
        <ImportRepositoryForm
          isSubmitting={create.isPending}
          error={create.error ? errorMessage(create.error) : null}
          onSubmit={(body) => create.mutate(body)}
          onClose={() => setIsImporting(false)}
        />
      ) : selectedId === null ? (
        <EmptyDetail title="Pick a repository">Import a repository to inspect its files and history.</EmptyDetail>
      ) : (
        <QueryContent query={detail}>{(repository) => <RepositoryIntelligence repository={repository} />}</QueryContent>
      )}
    </FeatureLayout>
  )
}
