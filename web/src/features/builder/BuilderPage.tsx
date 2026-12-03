import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './api'
import type { Spec } from './api'
import { errorMessage } from '../../shared/api'
import { useSelection } from '../../shared/navigation'
import { EmptyDetail, FeatureLayout, ListItem, QueryContent } from '../../shared/layout'
import { StateBadge } from '../../shared/ui'
import { SpecDetail } from './SpecDetail'

type SpecListProps = { specs: Spec[]; selectedId: string | null; onSelect: (id: string) => void }

function SpecList({ specs, selectedId, onSelect }: SpecListProps) {
  if (specs.length === 0)
    return <p className="px-4 py-2 text-muted">No specs yet. Add a task spec on the host, then refresh.</p>
  return (
    <ul>
      {specs.map((spec) => (
        <ListItem key={spec.id} selected={selectedId === spec.id} onSelect={() => onSelect(spec.id)}>
          <span className="min-w-0 truncate font-mono text-[12px]">{spec.id}</span>
          <StateBadge state={spec.problem !== null ? 'spec error' : spec.built ? 'built' : 'not built'} />
        </ListItem>
      ))}
    </ul>
  )
}

type SelectedSpecProps = {
  specs: Spec[]
  selectedId: string | null
  isBusy: boolean
  error: string | null
  onBuild: (id: string) => void
}

function SelectedSpec({ specs, selectedId, isBusy, error, onBuild }: SelectedSpecProps) {
  if (selectedId === null)
    return <EmptyDetail title="Pick a spec">Build a task from its spec, then validate it on the host.</EmptyDetail>
  const spec = specs.find((item) => item.id === selectedId)
  if (!spec) return <EmptyDetail title="Spec not found">Select an available spec from the list.</EmptyDetail>
  return <SpecDetail spec={spec} isBusy={isBusy} error={error} onBuild={() => onBuild(spec.id)} />
}

export function BuilderPage() {
  const queryClient = useQueryClient()
  const [selectedId, select] = useSelection('builder')
  const specs = useQuery({ queryKey: ['specs'], queryFn: api.specs })
  const build = useMutation({
    mutationFn: api.build,
    onSuccess: (spec) => {
      queryClient.setQueryData<Spec[]>(
        ['specs'],
        (current) => current?.map((item) => (item.id === spec.id ? spec : item)) ?? [spec],
      )
      void queryClient.invalidateQueries({ queryKey: ['specs'] })
    },
  })
  return (
    <FeatureLayout
      title="Builder"
      list={
        <QueryContent query={specs} placement="list">
          {(data) => (
            <SpecList
              specs={data}
              selectedId={selectedId}
              onSelect={(id) => {
                build.reset()
                select(id)
              }}
            />
          )}
        </QueryContent>
      }
    >
      <QueryContent query={specs}>
        {(data) => (
          <SelectedSpec
            specs={data}
            selectedId={selectedId}
            isBusy={build.isPending}
            error={build.error && build.variables === selectedId ? errorMessage(build.error) : null}
            onBuild={(id) => build.mutate(id)}
          />
        )}
      </QueryContent>
    </FeatureLayout>
  )
}
