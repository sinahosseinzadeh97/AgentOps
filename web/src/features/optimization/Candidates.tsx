// Every candidate of a session, in order: its file, its development result, the gate's decision, its
// held-out evaluation (sealed until the gate accepts it), and the steps that are open to a person now.
import { useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, percent, plural, shortHash } from './api'
import type { Candidate, Holdout, Session, Step } from './api'
import { DecisionView } from './Decision'
import { EVIDENCE_BLOCK } from '../../shared/evidence'
import { FIELD } from '../../shared/forms'
import { QueryContent } from '../../shared/layout'
import { openExperiment } from '../../shared/navigation'
import { Button, Flag, StateBadge } from '../../shared/ui'

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[9rem_minmax(0,1fr)] gap-x-6 border-t border-line py-2">
      <dt className="text-muted">{term}</dt>
      <dd className="flex min-w-0 flex-col gap-1">{children}</dd>
    </div>
  )
}

/** The instruction file, fetched when asked for and shown as text: it is untrusted, and never markup. */
function BundleText({ bundleId }: { bundleId: string }) {
  const bundle = useQuery({ queryKey: ['bundle', bundleId], queryFn: () => api.bundle(bundleId), staleTime: Infinity })
  return (
    <QueryContent query={bundle} placement="list" loading="Loading the file…">
      {(found) => <pre className={EVIDENCE_BLOCK}>{found.content}</pre>}
    </QueryContent>
  )
}

function Development({ candidate }: { candidate: Candidate }) {
  const found = candidate.development
  if (!found) return <p className="text-muted">No trial has been queued for this candidate.</p>
  return (
    <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
      {found.state === 'running' || found.rate === null ? (
        <span className="text-muted">{found.state === 'running' ? 'trials running' : 'no attempt was decided'}</span>
      ) : (
        <span className="font-mono">{found.met} of {found.decided} solved · {percent(found.rate)}</span>
      )}
      {found.decided < found.attempts && found.state !== 'running' && (
        <span className="text-warn">{plural(found.attempts - found.decided, 'attempt')} without an outcome</span>
      )}
      <StateBadge state={found.state} />
      <Button onClick={() => openExperiment(found.experiment_id)}>Open the experiment</Button>
    </p>
  )
}

function HoldoutView({ holdout }: { holdout: Holdout }) {
  const rate = holdout.rate ?? null
  return (
    <>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <StateBadge state={holdout.status} />
        {typeof holdout.look === 'number' && (
          <Flag>
            look {holdout.look}
            {typeof holdout.dataset_look === 'number' && holdout.dataset_look !== holdout.look && ` · ${holdout.dataset_look} on this dataset version`}
          </Flag>
        )}
        {holdout.status === 'available' && rate && typeof rate.value === 'number' && (
          <span className="font-mono">
            {holdout.met} of {holdout.decided} solved · {percent(rate.value)}
            {typeof rate.low === 'number' && typeof rate.high === 'number' && (
              <span className="text-muted"> · 95% interval {percent(rate.low)} to {percent(rate.high)}</span>
            )}
          </span>
        )}
        {holdout.status === 'running' && <span className="text-muted">its trials are running; no number is shown before they end</span>}
      </p>
      {holdout.reason && <p className="text-muted">{holdout.reason}</p>}
      {holdout.note && <p className="text-warn">{holdout.note}</p>}
    </>
  )
}

type ReasonStepProps = { label: string; confirm: string; disabled: boolean; onConfirm: (reason: string) => void }

/** A step that needs a reason: the button opens a one-line form, and the reason is stored with the step. */
function ReasonStep({ label, confirm, disabled, onConfirm }: ReasonStepProps) {
  const [isOpen, setIsOpen] = useState(false)
  const [reason, setReason] = useState('')
  if (!isOpen) return <Button onClick={() => setIsOpen(true)} disabled={disabled}>{label}…</Button>
  function handleSubmit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault()
    onConfirm(reason.trim())
    setIsOpen(false)
    setReason('')
  }
  return (
    <form className="flex w-full flex-wrap items-center gap-2" onSubmit={handleSubmit}>
      <input className={`${FIELD} max-w-md`} value={reason} onChange={(event) => setReason(event.target.value)}
        placeholder="Why" aria-label={`Reason to ${label.toLowerCase()}`} maxLength={2000} required autoFocus />
      <Button type="submit" variant="danger" disabled={disabled || reason.trim() === ''}>{confirm}</Button>
      <Button onClick={() => setIsOpen(false)}>Cancel</Button>
    </form>
  )
}

type StepsProps = { candidate: Candidate; session: Session; actor: string; isBusy: boolean; onStep: (step: Step) => void }

function Steps({ candidate, session, actor, isBusy, onStep }: StepsProps) {
  const by = actor.trim()
  const blocked = isBusy || by === ''
  const next = session.limits.next_evaluation
  const id = candidate.id
  const development = candidate.development
  if (candidate.state === 'proposed' || candidate.state === 'approved') {
    return (
      <>
        {candidate.state === 'proposed' && (
          <Button variant="primary" disabled={blocked} onClick={() => onStep({ kind: 'approve', candidate: id, by })}>Approve</Button>
        )}
        {candidate.state === 'approved' && (
          <Button variant="primary" disabled={isBusy || !next.allowed} onClick={() => onStep({ kind: 'evaluate', candidate: id })}>
            Queue development trials
          </Button>
        )}
        <ReasonStep label="Turn down" confirm="Turn down" disabled={blocked} onConfirm={(reason) => onStep({ kind: 'reject', candidate: id, by, reason })} />
        {candidate.state === 'approved' && !next.allowed && (
          <p className="flex w-full flex-wrap items-baseline gap-x-2">
            <Flag>{(next.code ?? 'refused').replaceAll('_', ' ')}</Flag>
            <span className="text-muted">{next.reason}</span>
          </p>
        )}
      </>
    )
  }
  if (candidate.state === 'evaluating') {
    const hasEnded = development !== null && development !== undefined && development.state !== 'running'
    return (
      <Button variant="primary" disabled={isBusy || !hasEnded} onClick={() => onStep({ kind: 'decide', candidate: id })}>
        {hasEnded ? 'Apply the gate' : 'The gate waits for the trials to end'}
      </Button>
    )
  }
  if (candidate.state === 'accepted' && !candidate.is_champion) {
    return <ReasonStep label="Restore as champion" confirm="Restore" disabled={blocked}
      onConfirm={(reason) => onStep({ kind: 'rollback', candidate: id, by, reason })} />
  }
  return <p className="text-dim">Nothing is open for this candidate.</p>
}

type CandidateCardProps = StepsProps

function CandidateCard(props: CandidateCardProps) {
  const { candidate } = props
  const [showsFile, setShowsFile] = useState(false)
  const bundle = candidate.bundle
  const title = candidate.seq === 0 ? 'Baseline' : `Candidate ${candidate.seq}`
  return (
    <section aria-label={title} className={`border-l-2 pl-4 ${candidate.is_champion ? 'border-accent' : 'border-line'}`}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h3 className="font-medium">{title}</h3>
        <StateBadge state={candidate.state} />
        {candidate.is_champion && <span className="font-mono text-[11px] text-accent">champion</span>}
        <span className="font-mono text-[11px] font-normal text-muted">
          {bundle.name} v{bundle.version} · {shortHash(bundle.sha256)} · {bundle.size_bytes} B
        </span>
        <Button aria-expanded={showsFile} onClick={() => setShowsFile((shown) => !shown)}>{showsFile ? 'Hide the file' : 'Show the file'}</Button>
      </div>
      <p className="mt-1 text-[12px] text-muted">
        {candidate.seq === 0 ? `the session's starting file, by ${candidate.proposed_by}` : `supplied by ${candidate.proposed_by} (${candidate.source})`}
        {candidate.seq > 0 && (candidate.approved_by ? ` · approved by ${candidate.approved_by}` : ' · not approved: nothing can be spent on it')}
        {typeof candidate.parent_seq === 'number' && ` · judged against ${candidate.parent_seq === 0 ? 'the baseline' : `candidate ${candidate.parent_seq}`}`}
      </p>
      {candidate.note && <p className="mt-1">{candidate.note}</p>}
      {showsFile && <div className="mt-2"><BundleText bundleId={bundle.id} /></div>}
      <dl className="mt-2 border-b border-line">
        <Row term="Development"><Development candidate={candidate} /></Row>
        {candidate.decision && <Row term="Decision"><DecisionView decision={candidate.decision} /></Row>}
        <Row term="Held-out"><HoldoutView holdout={candidate.holdout} /></Row>
        <Row term="Open steps"><div className="flex flex-wrap items-center gap-2"><Steps {...props} /></div></Row>
      </dl>
    </section>
  )
}

type CandidatesProps = Omit<StepsProps, 'candidate'>

export function Candidates({ session, actor, isBusy, onStep }: CandidatesProps) {
  return (
    <div className="flex flex-col gap-8">
      {session.candidates.toReversed().map((candidate) => (
        <CandidateCard key={candidate.id} candidate={candidate} session={session} actor={actor} isBusy={isBusy} onStep={onStep} />
      ))}
    </div>
  )
}
