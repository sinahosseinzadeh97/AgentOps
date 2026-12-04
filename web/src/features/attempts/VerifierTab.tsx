import type { UseQueryResult } from '@tanstack/react-query'
import type { ArtifactContent, Check } from './api'
import { CheckTable, EVIDENCE_BLOCK, Redactions } from '../../shared/evidence'
import { QueryContent, Section } from '../../shared/layout'
import { Unavailable } from '../../shared/ui'

function VerifierOutput({ artifact }: { artifact: ArtifactContent }) {
  if (artifact.status === 'unavailable') return <Unavailable reason={artifact.reason ?? 'verifier output not recorded'} />
  return (
    <div className="flex flex-col gap-3">
      <Redactions counts={artifact.redactions} />
      {artifact.text === '' ? <p className="text-muted">The verifier printed nothing.</p> : <pre className={EVIDENCE_BLOCK}>{artifact.text}</pre>}
      {artifact.truncated && <p className="font-mono text-[11px] text-warn">cut for display</p>}
    </div>
  )
}

type VerifierProps = { checks: UseQueryResult<Check[], Error>; output: UseQueryResult<ArtifactContent, Error> }

export function VerifierTab({ checks, output }: VerifierProps) {
  return (
    <div className="flex flex-col gap-8">
      <Section title="Verifier checks" level={2}><QueryContent query={checks}>{(data) => <CheckTable checks={data} />}</QueryContent></Section>
      <Section title="Verifier output" level={2}><QueryContent query={output}>{(artifact) => <VerifierOutput artifact={artifact} />}</QueryContent></Section>
    </div>
  )
}
