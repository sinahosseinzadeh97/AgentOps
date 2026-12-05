// One attempt's judged checks: what each reads as, every judge's answer, and a person's overrides.
// A judge's findings and a person's reason are text shaped by evidence an agent wrote: shown as text only.
import { useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import type { components } from '../../api-types'
import { errorMessage, post, request } from '../../shared/api'
import { FIELD } from '../../shared/forms'
import { DataTable, QueryContent, Section } from '../../shared/layout'
import { JudgedBy } from '../../shared/metrics'
import { Button, Flag, Notice, Score } from '../../shared/ui'

type Schemas = components['schemas']
type Judging = Schemas['JudgingOut']
type CheckJudging = Schemas['CheckJudgingOut']
type Assessment = Schemas['AssessmentOut']
type Judge = Schemas['JudgeOut']
type Ruling = { check_id: string; score: number; reason: string; by: string }

const path = (id: string): string => `/attempts/${encodeURIComponent(id)}`
const api = {
  judging: (id: string): Promise<Judging> => request(`${path(id)}/judging`),
  judges: (): Promise<Judge[]> => request('/judges'),
  ask: (id: string, judge: string, by: string): Promise<Judging> => request(`${path(id)}/judge`, post({ judge, requested_by: by })),
  override: (id: string, ruling: Ruling): Promise<Judging> => request(`${path(id)}/overrides`, post(ruling)),
}

const CELL = 'py-2 pr-4 align-top'

function Combined({ check }: { check: CheckJudging }) {
  const { combined } = check
  if (combined.status !== 'scored') return <p className="text-muted">unavailable: {combined.reason}</p>
  return (
    <p className="flex flex-wrap items-center gap-2">
      <span className="font-mono">reads as <Score value={combined.score} /> {combined.score}</span>
      <JudgedBy sources={combined.source ? [combined.source] : []} />
      {combined.disagreement && <Flag>judges disagree: {combined.low} to {combined.high}</Flag>}
    </p>
  )
}

function Result({ assessment }: { assessment: Assessment }) {
  if (assessment.status !== 'scored') {
    return <span className="text-muted">unavailable ({assessment.reason_code}): {assessment.reason}</span>
  }
  return (
    <div className="flex flex-col gap-1">
      <span className="font-mono"><Score value={assessment.score} /> {assessment.score}{!assessment.counts && <span className="ml-2 text-dim">not counted: earlier rubric</span>}</span>
      <ul className="text-[12px] text-muted">
        {assessment.criteria.map((criterion) => (
          <li key={String(criterion.id)}><span className="font-mono text-ink">{String(criterion.id)}: {String(criterion.verdict)}</span> · {String(criterion.finding)}</li>
        ))}
      </ul>
    </div>
  )
}

type OverrideFormProps = { check: CheckJudging; by: string; isPending: boolean; onOverride: (ruling: Ruling) => void }

function OverrideForm({ check, by, isPending, onOverride }: OverrideFormProps) {
  const [score, setScore] = useState(String(check.levels[check.levels.length - 1]))
  const [reason, setReason] = useState('')
  function submit(event: FormEvent): void {
    event.preventDefault()
    onOverride({ check_id: check.check_id, score: Number(score), reason, by })
    setReason('')
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3" aria-label={`Override ${check.check_id}`}>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`score-${check.check_id}`} className="text-muted">Score</label>
        <select id={`score-${check.check_id}`} className={FIELD} value={score} onChange={(event) => setScore(event.target.value)}>
          {check.levels.map((level) => <option key={level} value={String(level)}>{level}</option>)}
        </select>
      </div>
      <div className="flex min-w-64 flex-1 flex-col gap-1.5">
        <label htmlFor={`reason-${check.check_id}`} className="text-muted">Reason for the override</label>
        <input id={`reason-${check.check_id}`} className={FIELD} value={reason} required maxLength={2000} onChange={(event) => setReason(event.target.value)} />
      </div>
      <Button type="submit" disabled={isPending || by.trim() === '' || reason.trim() === ''}>Record override</Button>
    </form>
  )
}

type CheckProps = { check: CheckJudging; by: string; isPending: boolean; onOverride: (ruling: Ruling) => void }

function Check({ check, by, isPending, onOverride }: CheckProps) {
  return (
    <section aria-label={check.check_id} className="flex flex-col gap-3 border-t border-line pt-4">
      <h3 className="flex flex-wrap items-center gap-2 font-medium">
        <span className="font-mono">{check.check_id}</span>
        {check.rubric && <span className="font-mono text-[11px] font-normal text-muted">rubric v{check.rubric.version} · reads {check.rubric.inputs.join(', ')}</span>}
        {check.rubric && (check.rubric.blinded ? <span className="font-mono text-[11px] font-normal text-muted">blinded</span> : <Flag>unblinded</Flag>)}
      </h3>
      <Combined check={check} />
      {check.assessments.length > 0 && (
        <DataTable headings={['Judge', 'Rubric', 'Answer', 'Asked by']}>
          {check.assessments.map((assessment) => (
            <tr key={assessment.id} className="border-t border-line">
              <th scope="row" className={`${CELL} text-left font-medium`}>{assessment.judge}{assessment.simulated && <span className="ml-2"><Flag>simulated</Flag></span>}</th>
              <td className={`${CELL} font-mono text-[12px]`}>v{assessment.rubric_version}</td>
              <td className={CELL}><Result assessment={assessment} /></td>
              <td className={`${CELL} text-muted`}>{assessment.requested_by}</td>
            </tr>
          ))}
        </DataTable>
      )}
      {check.overrides.length > 0 && (
        <ul aria-label={`Overrides of ${check.check_id}`} className="flex flex-col gap-1">
          {check.overrides.map((ruling) => (
            <li key={ruling.id}>
              <span className="font-mono">override by {ruling.actor}: {ruling.score}</span>
              <span className="ml-2 whitespace-pre-wrap text-muted">{ruling.reason}</span>
              <span className="ml-2 font-mono text-[11px] text-dim">{new Date(ruling.created_at).toLocaleString()}</span>
            </li>
          ))}
        </ul>
      )}
      <OverrideForm check={check} by={by} isPending={isPending} onOverride={onOverride} />
    </section>
  )
}

export function JudgesTab({ attemptId }: { attemptId: string }) {
  const queryClient = useQueryClient()
  const [by, setBy] = useState('')
  const [judge, setJudge] = useState('sim-judge')
  const judging = useQuery({ queryKey: ['attempt', attemptId, 'judging'], queryFn: () => api.judging(attemptId) })
  const judges = useQuery({ queryKey: ['judges'], queryFn: api.judges })
  function accept(next: Judging): void {
    queryClient.setQueryData(['attempt', attemptId, 'judging'], next)
    void queryClient.invalidateQueries({ queryKey: ['attempt', attemptId], exact: true }) // the outcomes changed with it
  }
  const ask = useMutation({ mutationFn: () => api.ask(attemptId, judge, by), onSuccess: accept })
  const override = useMutation({ mutationFn: (ruling: Ruling) => api.override(attemptId, ruling), onSuccess: accept })
  const failure = ask.isError ? ask.error : override.isError ? override.error : null
  return (
    <Section title="Judges" level={2}>
      <div className="flex flex-col gap-5">
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex flex-col gap-1.5">
            <label htmlFor="judging-by" className="text-muted">Your name</label>
            <input id="judging-by" className={FIELD} value={by} maxLength={80} onChange={(event) => setBy(event.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <label htmlFor="judging-judge" className="text-muted">Judge</label>
            <select id="judging-judge" className={FIELD} value={judge} onChange={(event) => setJudge(event.target.value)}>
              {(judges.data ?? []).map((each) => (
                <option key={each.name} value={each.name}>{each.name} ({each.kind === 'simulated' ? 'simulated' : `model, ${each.verification}`})</option>
              ))}
            </select>
          </div>
          <Button variant="primary" disabled={ask.isPending || by.trim() === ''} onClick={() => ask.mutate()}>Ask this judge</Button>
        </div>
        {failure && <Notice tone="error">{errorMessage(failure)}</Notice>}
        <QueryContent query={judging}>
          {(data) => (
            <>
              <Notice>{data.rule}</Notice>
              {data.checks.map((check) => <Check key={check.check_id} check={check} by={by} isPending={override.isPending} onOverride={override.mutate} />)}
            </>
          )}
        </QueryContent>
      </div>
    </Section>
  )
}
