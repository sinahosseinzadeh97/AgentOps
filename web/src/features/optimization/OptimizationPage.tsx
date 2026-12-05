// The Optimization Lab: owns the selected session, its query (refetched while trials run) and every step.
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, isBusy } from './api'
import type { Session, SessionSummary, Step } from './api'
import { NewSessionForm } from './NewSessionForm'
import type { NewSession } from './NewSessionForm'
import { SessionDetail } from './SessionDetail'
import { errorMessage } from '../../shared/api'
import { EmptyDetail, FeatureLayout, ListItem, QueryContent } from '../../shared/layout'
import { useSelection } from '../../shared/navigation'
import { Button } from '../../shared/ui'

const REFRESH_MS = 3000 // while trials run; the view changes without anyone acting

type SessionListProps = { items: SessionSummary[]; selectedId: string | null; onSelect: (id: string) => void }

function SessionList({ items, selectedId, onSelect }: SessionListProps) {
  if (items.length === 0) return <p className="px-4 py-2 text-muted">No session yet. Open the first one.</p>
  return (
    <ul>
      {items.map((item) => (
        <ListItem key={item.id} selected={selectedId === item.id} onSelect={() => onSelect(item.id)}>
          <span className="min-w-0">
            <span className="block truncate font-medium">{item.name}</span>
            <span className="block font-mono text-[11px] text-muted">
              {item.agent_name} · {item.dataset_name} v{item.dataset_version} · champion {item.champion_seq === 0 ? 'baseline' : item.champion_seq}
            </span>
          </span>
          {item.simulated && <span className="font-mono text-[11px] text-warn">simulated</span>}
        </ListItem>
      ))}
    </ul>
  )
}

export function OptimizationPage() {
  const queryClient = useQueryClient()
  const [selectedId, select] = useSelection('optimization')
  const [isCreating, setIsCreating] = useState(false)
  const sessions = useQuery({ queryKey: ['optimization-sessions'], queryFn: api.sessions })
  const detail = useQuery({
    queryKey: ['optimization-session', selectedId],
    queryFn: () => api.session(selectedId ?? ''),
    enabled: selectedId !== null,
    refetchInterval: (query) => (query.state.data && isBusy(query.state.data) ? REFRESH_MS : false),
  })
  const options = useQuery({
    queryKey: ['optimization-options'],
    queryFn: async () => {
      const [agents, datasets] = await Promise.all([api.agents(), api.datasets()])
      return { agents: agents.items, datasets: datasets.items }
    },
    enabled: isCreating,
  })
  function accept(session: Session): void {
    queryClient.setQueryData(['optimization-session', session.id], session)
    void queryClient.invalidateQueries({ queryKey: ['optimization-sessions'] })
  }
  const open = useMutation({
    mutationFn: (input: NewSession) => api.open(input.body, input.bundleName, input.content),
    onSuccess: (session) => {
      accept(session)
      setIsCreating(false)
      select(session.id)
    },
  })
  const step = useMutation({ mutationFn: (action: Step) => api.step(selectedId ?? '', action), onSuccess: accept })

  return (
    <FeatureLayout
      title="Optimization Lab"
      action={<Button onClick={() => { open.reset(); setIsCreating(true) }}>New</Button>}
      list={
        <QueryContent query={sessions} placement="list">
          {(page) => (
            <SessionList items={page.items} selectedId={isCreating ? null : selectedId}
              onSelect={(id) => { setIsCreating(false); step.reset(); select(id) }} />
          )}
        </QueryContent>
      }
    >
      {isCreating ? (
        <QueryContent query={options} loading="Loading agents and datasets…">
          {(found) => (
            <NewSessionForm agents={found.agents} datasets={found.datasets} isSubmitting={open.isPending}
              error={open.error ? errorMessage(open.error) : null} onSubmit={(input) => open.mutate(input)}
              onClose={() => setIsCreating(false)} />
          )}
        </QueryContent>
      ) : selectedId === null ? (
        <EmptyDetail title="Pick a session">
          A session tries candidate instruction files against its champion on development tasks. A person approves each
          candidate, a deterministic gate decides, and held-out tasks stay sealed until the gate accepts one.
        </EmptyDetail>
      ) : (
        <QueryContent query={detail}>
          {(session) => (
            <SessionDetail key={session.id} session={session} isBusy={step.isPending}
              error={step.error ? errorMessage(step.error) : null} onStep={(action) => step.mutate(action)} />
          )}
        </QueryContent>
      )}
    </FeatureLayout>
  )
}
