import type { UseQueryResult } from '@tanstack/react-query'
import type { AttemptDetail, Step, Trace } from './api'
import { KindLabel } from '../../shared/agents'
import { EVIDENCE_BLOCK, Redactions } from '../../shared/evidence'
import { QueryContent, Section } from '../../shared/layout'
import { Button, Notice, Unavailable } from '../../shared/ui'

type TraceProps = {
  attempt: AttemptDetail
  query: UseQueryResult<Trace, Error>
  offset: number
  onOffset: (offset: number) => void
}

function TraceStep({ step }: { step: Step }) {
  return (
    <Section title={`Step ${step.step_id} · ${step.source}`}>
      <div className="flex flex-col gap-3">
        <pre className={EVIDENCE_BLOCK}>{step.message}</pre>
        {step.reasoning !== null && <details>
          <summary className="cursor-pointer text-muted">Reasoning</summary>
          <pre className={EVIDENCE_BLOCK}>{step.reasoning}</pre>
        </details>}
        {step.tool_calls.map((call, index) => <div key={index}>
          <p className="mb-1 font-mono text-[11px] text-muted">Tool: {call.name}</p>
          <pre className={EVIDENCE_BLOCK}>{call.arguments}</pre>
        </div>)}
        {step.observations.map((observation, index) => <div key={index}>
          <p className="mb-1 font-mono text-[11px] text-muted">Observation · call {observation.call_id ?? <Unavailable reason="call id not recorded" />}</p>
          <pre className={EVIDENCE_BLOCK}>{observation.content}</pre>
        </div>)}
        {step.truncated && <p className="font-mono text-[11px] text-warn">cut for display</p>}
      </div>
    </Section>
  )
}

function TraceContent({ trace, attempt, offset, onOffset }: { trace: Trace } & Omit<TraceProps, 'query'>) {
  const first = trace.steps.length === 0 ? 0 : offset + 1
  return (
    <div className="flex flex-col gap-5">
      <p className="font-mono text-[11px] text-muted">
        schema {trace.schema_version} · {trace.agent_name ?? <Unavailable reason="agent name not recorded in trajectory" />}
        <KindLabel kind={attempt.agent.kind} />
        {trace.simulated && attempt.agent.kind !== 'simulated' && <KindLabel kind="simulated" />}
        {' · '}<Redactions counts={trace.redactions} />
      </p>
      <div className="flex items-center gap-3">
        <Button disabled={offset === 0} onClick={() => onOffset(Math.max(0, offset - 50))}>Previous</Button>
        <p className="font-mono text-[11px] text-muted" aria-live="polite">steps {first}–{offset + trace.steps.length} of {trace.total}</p>
        <Button disabled={offset + 50 >= trace.total} onClick={() => onOffset(offset + 50)}>Next</Button>
      </div>
      {trace.steps.map((step) => <TraceStep key={step.step_id} step={step} />)}
    </div>
  )
}

export function TraceTab({ attempt, query, ...paging }: TraceProps) {
  const artifact = attempt.artifacts.find((item) => item.kind === 'trajectory')
  return (
    <Section title="Trace" level={2}>
      {artifact?.status !== 'stored' ? <Notice>No trajectory was stored: {artifact?.reason ?? 'no evidence was collected for this attempt'}.</Notice> : (
        <QueryContent query={query}>{(trace) => <TraceContent trace={trace} attempt={attempt} {...paging} />}</QueryContent>
      )}
    </Section>
  )
}
