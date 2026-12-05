// One optimization session: what it may still spend, a form for the next candidate, every candidate with
// its decision, and the three append-only records behind them.
import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { MAX_FILE_CHARACTERS, plural } from './api'
import type { Limits, Session, Step } from './api'
import { Candidates } from './Candidates'
import { FIELD } from '../../shared/forms'
import { DataTable, Section } from '../../shared/layout'
import { openExperiment } from '../../shared/navigation'
import { Button, Flag, Notice, Unavailable } from '../../shared/ui'

function Meter({ label, used, of, children }: { label: string; used: number; of: number; children?: ReactNode }) {
  const share = Math.min(1, of > 0 ? used / of : 0)
  return (
    <div className="flex min-w-48 flex-1 flex-col gap-1">
      <p className="text-muted">{label}</p>
      <p className="font-mono text-[15px]">{used} <span className="text-muted">of {of}</span></p>
      <svg role="img" aria-label={`${label}: ${used} of ${of}`} className="block h-1 w-full">
        <line x1="0" x2="100%" y1="50%" y2="50%" className="stroke-line" strokeWidth="4" />
        <line x1="0" x2={`${share * 100}%`} y1="50%" y2="50%" className={share >= 1 ? 'stroke-warn' : 'stroke-ink'} strokeWidth="4" />
      </svg>
      {children}
    </div>
  )
}

/** Cost as it was recorded. One nobody recorded is a dash with the reason, never a zero. */
function Cost({ limits }: { limits: Limits }) {
  const unrecorded = limits.cost_unrecorded
  return (
    <div className="flex min-w-48 flex-1 flex-col gap-1">
      <p className="text-muted">Cost recorded</p>
      <p className="font-mono text-[15px]">
        {limits.cost_usd === null
          ? <Unavailable reason={unrecorded > 0 ? `${plural(unrecorded, 'trial')} ended without a recorded cost` : 'no trial has ended'} />
          : `$${limits.cost_usd}`}{' '}
        <span className="text-muted">{limits.cost_budget_usd === null ? 'no cost budget' : `of $${limits.cost_budget_usd}`}</span>
      </p>
      <p className="text-[12px] text-muted">
        {unrecorded > 0
          ? `${plural(unrecorded, 'trial')} ended without a recorded cost: unavailable, not zero.`
          : limits.cost_usd === null ? 'No trial has ended yet.' : 'Every trial that ran recorded its cost.'}
      </p>
    </div>
  )
}

function LimitsPanel({ limits }: { limits: Limits }) {
  const next = limits.next_evaluation
  return (
    <Section title="Limits, checked before any trial is queued" level={2}>
      <div className="flex flex-wrap gap-x-10 gap-y-4">
        <Meter label="Iterations" used={limits.iterations_used} of={limits.max_iterations} />
        <Meter label="Trials queued" used={limits.attempts_used} of={limits.attempt_budget} />
        <Cost limits={limits} />
      </div>
      <p className="mt-3 flex flex-wrap items-baseline gap-x-2">
        <span className="text-muted">One more candidate's development trials:</span>
        {next.allowed ? <span className="text-ok">can be queued</span> : (
          <>
            <Flag>{(next.code ?? 'refused').replaceAll('_', ' ')}</Flag>
            <span>{next.reason}</span>
          </>
        )}
      </p>
    </Section>
  )
}

type ProposeFormProps = { actor: string; isBusy: boolean; onStep: (step: Step) => void }

function ProposeForm({ actor, isBusy, onStep }: ProposeFormProps) {
  const [content, setContent] = useState('')
  const [note, setNote] = useState('')
  const canSubmit = content.trim() !== '' && actor.trim() !== '' && !isBusy
  function handleSubmit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault()
    onStep({ kind: 'propose', content, note: note.trim(), by: actor.trim() })
    setContent('')
    setNote('')
  }
  return (
    <Section title="Put a candidate forward" level={2}>
      <form className="flex max-w-3xl flex-col gap-3" onSubmit={handleSubmit}>
        <p className="text-muted">
          A candidate is an instruction file a person supplies. Proposing costs nothing: no trial is queued until a
          person approves it. A model-backed proposer is registered and not available: it has never run here.
        </p>
        <label className="flex flex-col gap-1.5">
          <span className="text-muted">Instruction file</span>
          <textarea className={`${FIELD} h-40 font-mono text-[12px]`} value={content} maxLength={MAX_FILE_CHARACTERS}
            onChange={(event) => setContent(event.target.value)} spellCheck={false} required />
        </label>
        <label className="flex flex-col gap-1.5">
          <span className="text-muted">Note (optional)</span>
          <input className={FIELD} value={note} maxLength={2000} onChange={(event) => setNote(event.target.value)} />
        </label>
        <div><Button type="submit" variant="primary" disabled={!canSubmit}>Propose</Button></div>
      </form>
    </Section>
  )
}

function Records({ session }: { session: Session }) {
  const name = (seq: number): string => (seq === 0 ? 'baseline' : `candidate ${seq}`)
  return (
    <>
      <Section title="Champion history (append-only)" level={2}>
        <DataTable headings={['Champion', 'Cause', 'By', 'Reason', 'When']}>
          {session.champion_history.map((row) => (
            <tr key={`${row.at}-${row.cause}`} className="border-t border-line">
              <th scope="row" className="py-1.5 pr-4 text-left font-normal">{name(row.candidate_seq)}</th>
              <td className="py-1.5 pr-4 font-mono text-[11px]">{row.cause}</td>
              <td className="py-1.5 pr-4">{row.actor}</td>
              <td className="py-1.5 pr-4 text-muted">{row.reason}</td>
              <td className="py-1.5 font-mono text-[11px] text-muted">{new Date(row.at).toLocaleString()}</td>
            </tr>
          ))}
        </DataTable>
      </Section>
      <Section title="Ledger (append-only)" level={2}>
        <DataTable headings={['Entry', 'For', 'Purpose', 'Trials', 'Cost recorded', 'Without a cost', 'Experiment']}>
          {session.ledger.map((row) => (
            <tr key={row.id} className="border-t border-line">
              <th scope="row" className="py-1.5 pr-4 text-left font-mono text-[11px] font-normal">{row.kind}</th>
              <td className="py-1.5 pr-4">{name(row.candidate_seq)}</td>
              <td className="py-1.5 pr-4">{row.purpose}</td>
              <td className="py-1.5 pr-4 font-mono">{row.attempts}</td>
              <td className="py-1.5 pr-4 font-mono">
                {row.kind === 'reserved' ? <span className="text-dim">not ended when queued</span>
                  : row.cost_usd === null ? <Unavailable reason="no trial recorded a cost" /> : `$${row.cost_usd}`}
              </td>
              <td className="py-1.5 pr-4 font-mono">{row.unrecorded ?? ''}</td>
              <td className="py-1.5"><Button onClick={() => openExperiment(row.experiment_id)}>Open</Button></td>
            </tr>
          ))}
        </DataTable>
        <p className="mt-2 text-[12px] text-muted">
          "reserved" is trials queued; "settled" is what they recorded once all of them had ended.
        </p>
      </Section>
    </>
  )
}

type SessionDetailProps = { session: Session; isBusy: boolean; error: string | null; onStep: (step: Step) => void }

export function SessionDetail({ session, isBusy, error, onStep }: SessionDetailProps) {
  const [actor, setActor] = useState(session.created_by)
  return (
    <article className="flex flex-col gap-8 px-8 py-6">
      <header>
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-[22px] font-semibold tracking-tight">{session.name}</h2>
          {session.simulated && <Flag>simulated agent</Flag>}
        </div>
        <p className="mt-1 text-muted">
          <span className="font-mono text-ink">{session.agent_name}</span> on{' '}
          <span className="font-mono text-ink">{session.dataset_name} v{session.dataset_version}</span>
          {' · '}{plural(session.development_tasks, 'development task')} · {plural(session.held_out_tasks, 'held-out task')}, sealed
          {' · '}{plural(session.attempts_per_task, 'attempt')} per task · opened by {session.created_by}
        </p>
        <p className="mt-1 text-muted">
          Held-out tasks have been run {plural(session.holdout_looks, 'time')} by this session
          {session.holdout_looks_on_dataset !== session.holdout_looks && ` and ${plural(session.holdout_looks_on_dataset, 'time')} by all sessions on this dataset version`}
          . Each look after the first is worth less: what was tried next was chosen knowing the result.
        </p>
      </header>
      {session.caveat && <Notice>{session.caveat}</Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      <LimitsPanel limits={session.limits} />
      <label className="flex max-w-xs flex-col gap-1.5">
        <span className="text-muted">Acting as (recorded with every approval, refusal and rollback)</span>
        <input className={FIELD} value={actor} maxLength={80} onChange={(event) => setActor(event.target.value)} required />
      </label>
      <ProposeForm actor={actor} isBusy={isBusy} onStep={onStep} />
      <Section title="Candidates, newest first" level={2}>
        <Candidates session={session} actor={actor} isBusy={isBusy} onStep={onStep} />
      </Section>
      <Records session={session} />
    </article>
  )
}
