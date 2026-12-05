// How this installation stands: the theme, what may be spent, what may be sent where, and credentials by name.
import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './api'
import type { Consent, ConsentCreate, Settings } from './api'
import { errorMessage } from '../../shared/api'
import { FIELD } from '../../shared/forms'
import { DataTable, QueryContent, Section } from '../../shared/layout'
import { useTheme } from '../../shared/theme'
import { Button, Flag, Notice } from '../../shared/ui'

const CELL = 'py-2 pr-4 align-top'
const CLASS_MEANING: Record<string, string> = {
  'repository-content': 'the task and the code: an instruction, a diff, the workspace an agent works in',
  evidence: 'what a trial left: the trajectory and the verifier’s facts',
}

function Appearance() {
  const [theme, select] = useTheme()
  return (
    <Section title="Appearance" level={2}>
      <div className="flex gap-2" role="group" aria-label="Theme">
        {(['dark', 'light'] as const).map((name) => (
          <Button key={name} aria-pressed={theme === name} variant={theme === name ? 'primary' : 'quiet'} onClick={() => select(name)}>
            {name === 'dark' ? 'Dark' : 'Light'}
          </Button>
        ))}
      </div>
    </Section>
  )
}

function Spend({ settings }: { settings: Settings }) {
  return (
    <Section title="Spending" level={2}>
      {settings.paid_calls_approved
        ? <Notice>Paid calls are approved for this process (AES_PAID_CALLS_APPROVED=1). A real agent still needs consent to its data flow.</Notice>
        : <Notice>Paid calls are not approved. No real agent is started and no model judge is asked, whatever consent says. It is switched on outside this page, by setting AES_PAID_CALLS_APPROVED=1 for the API and the worker.</Notice>}
    </Section>
  )
}

type GrantFormProps = { settings: Settings; by: string }

function GrantForm({ settings, by }: GrantFormProps) {
  const queryClient = useQueryClient()
  const [form, setForm] = useState<ConsentCreate>({ provider: settings.providers[0] ?? '', data_class: 'repository-content', granted_by: '', note: '' })
  const grant = useMutation({
    mutationFn: api.grant,
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['consents'] }),
  })
  function submit(event: FormEvent): void {
    event.preventDefault()
    grant.mutate({ ...form, granted_by: by })
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3" aria-label="Allow a data flow">
      <div className="flex flex-col gap-1.5">
        <label htmlFor="consent-provider" className="text-muted">Provider</label>
        <input id="consent-provider" className={FIELD} list="known-providers" value={form.provider} required
          pattern="[a-z0-9][a-z0-9.\-]*" onChange={(event) => setForm({ ...form, provider: event.target.value })} />
        <datalist id="known-providers">{settings.providers.map((name) => <option key={name} value={name} />)}</datalist>
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor="consent-class" className="text-muted">Class of data</label>
        <select id="consent-class" className={FIELD} value={form.data_class}
          onChange={(event) => setForm({ ...form, data_class: event.target.value === 'evidence' ? 'evidence' : 'repository-content' })}>
          {settings.data_classes.map((name) => <option key={name} value={name}>{name}</option>)}
        </select>
      </div>
      <div className="flex min-w-48 flex-1 flex-col gap-1.5">
        <label htmlFor="consent-note" className="text-muted">Note (optional)</label>
        <input id="consent-note" className={FIELD} value={form.note} maxLength={500} onChange={(event) => setForm({ ...form, note: event.target.value })} />
      </div>
      <Button type="submit" variant="primary" disabled={grant.isPending || by.trim() === ''}>Allow</Button>
      {grant.isError && <div className="basis-full"><Notice tone="error">{errorMessage(grant.error)}</Notice></div>}
    </form>
  )
}

type ConsentsProps = { consents: Consent[]; by: string }

function Consents({ consents, by }: ConsentsProps) {
  const queryClient = useQueryClient()
  const revoke = useMutation({
    mutationFn: (id: string) => api.revoke(id, by),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['consents'] }),
  })
  if (consents.length === 0) return <p className="text-muted">Nothing is allowed: no repository content and no evidence may be sent to any provider.</p>
  return (
    <>
      {revoke.isError && <Notice tone="error">{errorMessage(revoke.error)}</Notice>}
      <DataTable headings={['Provider', 'Class of data', 'Granted by', 'Note', 'State', '']}>
        {consents.map((consent) => (
          <tr key={consent.id} className="border-t border-line">
            <th scope="row" className={`${CELL} text-left font-medium`}>{consent.provider}</th>
            <td className={CELL}>{consent.data_class}</td>
            <td className={CELL}>{consent.granted_by} <span className="font-mono text-[11px] text-dim">{new Date(consent.granted_at).toLocaleString()}</span></td>
            <td className={`${CELL} text-muted`}>{consent.note}</td>
            <td className={CELL}>{consent.live ? <Flag>in force</Flag> : <span className="text-dim">revoked by {consent.revoked_by}</span>}</td>
            <td className={CELL}>{consent.live && (
              <Button variant="danger" disabled={revoke.isPending || by.trim() === ''} aria-label={`Revoke ${consent.data_class} to ${consent.provider}`}
                onClick={() => revoke.mutate(consent.id)}>Revoke</Button>
            )}</td>
          </tr>
        ))}
      </DataTable>
    </>
  )
}

function ConsentSection({ settings }: { settings: Settings }) {
  const [by, setBy] = useState('')
  const consents = useQuery({ queryKey: ['consents'], queryFn: api.consents })
  return (
    <Section title="Consent to data flows" level={2}>
      <div className="flex flex-col gap-4">
        <p className="text-muted">
          Sending anything to a provider needs a recorded consent for that provider and that class of data. It can be revoked at any time, and every grant and revocation is in the audit log.
        </p>
        <ul className="text-muted">
          {settings.data_classes.map((name) => <li key={name}><span className="font-mono text-[12px] text-ink">{name}</span>: {CLASS_MEANING[name] ?? ''}</li>)}
        </ul>
        <div className="flex max-w-xs flex-col gap-1.5">
          <label htmlFor="consent-by" className="text-muted">Your name</label>
          <input id="consent-by" className={FIELD} value={by} maxLength={80} onChange={(event) => setBy(event.target.value)} />
        </div>
        <GrantForm settings={settings} by={by} />
        <QueryContent query={consents}>{(data) => <Consents consents={data} by={by} />}</QueryContent>
      </div>
    </Section>
  )
}

function Credentials({ settings }: { settings: Settings }) {
  return (
    <Section title="Credentials" level={2}>
      <p className="mb-2 text-muted">A credential is named, never stored: only the name of the environment variable is recorded. Its value is read by the worker when a trial starts, and is shown nowhere.</p>
      <DataTable headings={['Used by', 'Kind', 'Provider', 'Variable']}>
        {settings.credentials.map((credential) => (
          <tr key={`${credential.kind}-${credential.used_by}`} className="border-t border-line">
            <th scope="row" className={`${CELL} text-left font-medium`}>{credential.used_by}</th>
            <td className={CELL}>{credential.kind}</td>
            <td className={CELL}>{credential.provider}</td>
            <td className={`${CELL} font-mono text-[12px]`}>{credential.env}</td>
          </tr>
        ))}
      </DataTable>
    </Section>
  )
}

function Installation({ settings }: { settings: Settings }) {
  const rows: [string, string][] = [
    ['Version', settings.version],
    ['The API answers under', settings.allowed_hosts.join(', ')],
    ['Writes are accepted from', settings.cors_origins.join(', ')],
    ['Worker slots', String(settings.worker_concurrency)],
    ['Pinned Harbor', settings.harbor_installed ? 'installed' : 'not installed'],
  ]
  return (
    <Section title="Installation" level={2}>
      <dl className="grid max-w-2xl grid-cols-[14rem_minmax(0,1fr)] gap-x-4 gap-y-1.5">
        {rows.map(([name, value]) => (
          <div key={name} className="contents">
            <dt className="text-muted">{name}</dt>
            <dd className="font-mono text-[12px]">{value}</dd>
          </div>
        ))}
      </dl>
    </Section>
  )
}

export function SettingsPage() {
  const settings = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  return (
    <main className="relative h-full overflow-y-auto">
      <article className="flex flex-col gap-8 px-8 py-6">
        <h1 className="text-[22px] font-semibold tracking-tight">Settings</h1>
        <Appearance />
        <QueryContent query={settings}>
          {(data) => (
            <>
              <Spend settings={data} />
              <ConsentSection settings={data} />
              <Credentials settings={data} />
              <Installation settings={data} />
            </>
          )}
        </QueryContent>
      </article>
    </main>
  )
}
