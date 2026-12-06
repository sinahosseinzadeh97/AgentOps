// The registry: every agent and judge with what it is, whether it has run here, and how it is configured.
import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { components } from '../../api-types'
import { AgentGroups, KindLabel } from '../../shared/agents'
import { errorMessage, post, request } from '../../shared/api'
import { FIELD, FormActions } from '../../shared/forms'
import { DataTable, QueryContent, Section } from '../../shared/layout'
import { Button, Flag, Notice, Unavailable } from '../../shared/ui'

type Schemas = components['schemas']
type RegistryAgent = Schemas['AgentRegistryOut']
type Judge = Schemas['JudgeOut']
type Rubric = Schemas['RubricOut']
type AgentCreate = Schemas['AgentCreate']

const api = {
  registry: (): Promise<RegistryAgent[]> => request('/agents/registry'),
  judges: (): Promise<Judge[]> => request('/judges'),
  rubrics: (): Promise<Rubric[]> => request('/rubrics'),
  register: (body: AgentCreate): Promise<RegistryAgent> => request('/agents', post(body)),
}

const CELL = 'py-2 pr-4 align-top'
const EMPTY: AgentCreate = { name: '', harbor_agent: '', model: '', provider: '', credential_env: '', registered_by: '', version: '' }
const FIELDS: { key: keyof AgentCreate; label: string; hint: string; optional?: boolean }[] = [
  { key: 'name', label: 'Name', hint: 'lowercase letters, digits, . _ -' },
  { key: 'harbor_agent', label: 'Harbor agent', hint: "one of Harbor's own agents, such as codex" },
  { key: 'model', label: 'Model', hint: 'as the agent names it' },
  { key: 'provider', label: 'Provider', hint: 'who it sends data to, such as openai' },
  { key: 'credential_env', label: 'Credential variable', hint: 'the NAME of the variable, such as OPENAI_API_KEY. Never the value.' },
  { key: 'registered_by', label: 'Your name', hint: 'recorded in the audit log' },
  { key: 'version', label: 'Version (optional)', hint: "the release of the agent's tool every trial installs, such as 0.174.0. Left empty, each trial installs whatever is newest that day.", optional: true },
]

/** The pinned release of an agent's tool. An agent Harbor installs without one is flagged, never called "latest". */
function Pinned({ agent }: { agent: RegistryAgent }) {
  if (agent.version) return <span className="font-mono text-[12px]">{agent.version}</span>
  return agent.kind === 'real' ? <Flag>not pinned</Flag> : <Unavailable reason="installs no tool" />
}

/** What was actually run here, in words. A label alone proves nothing. */
function RanHere({ agent }: { agent: RegistryAgent }) {
  if (agent.trials_finished === 0) return <span className="text-muted">never run here</span>
  return <span>{agent.trials_finished} graded {agent.trials_finished === 1 ? 'trial' : 'trials'} here</span>
}

function AgentRows({ agents }: { agents: RegistryAgent[] }) {
  return (
    <DataTable headings={['Agent', 'Verification', 'Ran here', 'Model', 'Version', 'Provider', 'Credential', 'Configuration hash']}>
      {agents.map((agent) => (
        <tr key={agent.id} className="border-t border-line">
          <th scope="row" className={`${CELL} text-left font-medium`}>{agent.name}<KindLabel kind={agent.kind} /></th>
          <td className={CELL}>{agent.verification === 'verified' ? agent.verification : <Flag>{agent.verification}</Flag>}</td>
          <td className={CELL}><RanHere agent={agent} /></td>
          <td className={`${CELL} font-mono text-[12px]`}>{agent.model ?? <Unavailable reason="calls no model" />}</td>
          <td className={CELL}><Pinned agent={agent} /></td>
          <td className={CELL}>{agent.provider ?? <Unavailable reason="sends data to nobody" />}</td>
          <td className={`${CELL} font-mono text-[12px]`}>{agent.credential_env ?? <Unavailable reason="needs no credential" />}</td>
          <td className={`${CELL} font-mono text-[11px] text-muted`} title={agent.config_hash}>{agent.config_hash.slice(0, 12)}</td>
        </tr>
      ))}
    </DataTable>
  )
}

function RegisterForm({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient()
  const [form, setForm] = useState<AgentCreate>(EMPTY)
  const register = useMutation({
    mutationFn: api.register,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['registry'] })
      onClose()
    },
  })
  function submit(event: FormEvent): void {
    event.preventDefault()
    register.mutate({ ...form, version: form.version || null })
  }
  return (
    <form onSubmit={submit} className="flex max-w-xl flex-col gap-4" aria-label="Register a model agent">
      <Notice>Registering runs nothing and sends nothing. The agent is recorded as unverified until it has run here.</Notice>
      {FIELDS.map(({ key, label, hint, optional }) => (
        <div key={key} className="flex flex-col gap-1.5">
          <label htmlFor={`agent-${key}`} className="text-muted">{label}</label>
          <input id={`agent-${key}`} className={FIELD} value={form[key] ?? ''} required={!optional} autoComplete="off"
            onChange={(event) => setForm({ ...form, [key]: event.target.value })} aria-describedby={`agent-${key}-hint`} />
          <p id={`agent-${key}-hint`} className="text-[12px] text-dim">{hint}</p>
        </div>
      ))}
      <FormActions error={register.isError ? errorMessage(register.error) : null} label="Register" disabled={register.isPending} onClose={onClose} />
    </form>
  )
}

function Judges({ judges }: { judges: Judge[] }) {
  return (
    <DataTable headings={['Judge', 'Kind', 'Verification', 'Model', 'Credential', 'What it is']}>
      {judges.map((judge) => (
        <tr key={judge.name} className="border-t border-line">
          <th scope="row" className={`${CELL} text-left font-medium`}>{judge.name}</th>
          <td className={CELL}>{judge.kind === 'simulated' ? <Flag>simulated</Flag> : judge.kind}</td>
          <td className={CELL}>{judge.verification === 'verified' ? judge.verification : <Flag>{judge.verification}</Flag>}</td>
          <td className={`${CELL} font-mono text-[12px]`}>{judge.model ?? <Unavailable reason="calls no model" />}</td>
          <td className={`${CELL} font-mono text-[12px]`}>{judge.credential_env ?? <Unavailable reason="needs no credential" />}</td>
          <td className={`${CELL} text-muted`}>{judge.description}</td>
        </tr>
      ))}
    </DataTable>
  )
}

function Rubrics({ rubrics }: { rubrics: Rubric[] }) {
  if (rubrics.length === 0) return <p className="text-muted">No rubric is recorded yet. One is recorded for each check when a judge first runs.</p>
  return (
    <DataTable headings={['Check', 'Version', 'Scores', 'A judge is shown', 'Blinding', 'Criteria']}>
      {rubrics.map((rubric) => (
        <tr key={rubric.id} className="border-t border-line">
          <th scope="row" className={`${CELL} text-left font-mono text-[12px] font-normal`}>{rubric.check_id}</th>
          <td className={`${CELL} font-mono`}>v{rubric.version}</td>
          <td className={`${CELL} font-mono`}>{rubric.levels.join(', ')}</td>
          <td className={CELL}>{rubric.inputs.join(', ')}</td>
          <td className={CELL}>{rubric.blinded ? 'blinded' : <Flag>unblinded</Flag>}</td>
          <td className={`${CELL} text-muted`}>{rubric.criteria.map((criterion) => criterion.id).join(', ')}</td>
        </tr>
      ))}
    </DataTable>
  )
}

export function AgentsPage() {
  const [isRegistering, setIsRegistering] = useState(false)
  const registry = useQuery({ queryKey: ['registry'], queryFn: api.registry })
  const judges = useQuery({ queryKey: ['judges'], queryFn: api.judges })
  const rubrics = useQuery({ queryKey: ['rubrics'], queryFn: api.rubrics })
  return (
    <main className="relative h-full overflow-y-auto">
      <article className="flex flex-col gap-8 px-8 py-6">
        <header className="flex items-center justify-between gap-4">
          <h1 className="text-[22px] font-semibold tracking-tight">Agents and judges</h1>
          {!isRegistering && <Button onClick={() => setIsRegistering(true)}>Register a model agent</Button>}
        </header>
        {isRegistering && <RegisterForm onClose={() => setIsRegistering(false)} />}
        <QueryContent query={registry}>
          {(agents) => <AgentGroups items={agents} kind={(agent) => agent.kind}>{(items) => <AgentRows agents={items} />}</AgentGroups>}
        </QueryContent>
        <Section title="Judges" level={2}>
          <p className="mb-2 text-muted">A simulated judge applies fixed rules and calls no model. A model judge is an interface only: it cannot be asked.</p>
          <QueryContent query={judges}>{(data) => <Judges judges={data} />}</QueryContent>
        </Section>
        <Section title="Rubrics" level={2}>
          <QueryContent query={rubrics}>{(data) => <Rubrics rubrics={data} />}</QueryContent>
        </Section>
      </article>
    </main>
  )
}
