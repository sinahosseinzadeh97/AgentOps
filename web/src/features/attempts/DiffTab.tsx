import type { UseQueryResult } from '@tanstack/react-query'
import type { ArtifactContent } from './api'
import { EVIDENCE_BLOCK, Redactions } from '../../shared/evidence'
import { QueryContent, Section } from '../../shared/layout'
import { Unavailable } from '../../shared/ui'

function lineTone(line: string): string {
  if (line.startsWith('@@') || line.startsWith('diff ') || line.startsWith('index ') ||
    line.startsWith('---') || line.startsWith('+++')) return 'text-dim'
  if (line.startsWith('+')) return 'text-ok'
  if (line.startsWith('-')) return 'text-bad'
  return 'text-ink'
}

function DiffContent({ artifact }: { artifact: ArtifactContent }) {
  if (artifact.status === 'unavailable') return <Unavailable reason={artifact.reason ?? 'diff not recorded'} />
  return (
    <div className="flex flex-col gap-3">
      <Redactions counts={artifact.redactions} />
      <pre className={EVIDENCE_BLOCK}>{artifact.text.split('\n').map((line, index) => (
        <span key={index} className={lineTone(line)}>{line}{'\n'}</span>
      ))}</pre>
      {artifact.truncated && <p className="font-mono text-[11px] text-warn">cut for display</p>}
    </div>
  )
}

export function DiffTab({ query }: { query: UseQueryResult<ArtifactContent, Error> }) {
  return <Section title="Diff" level={2}><QueryContent query={query}>{(artifact) => <DiffContent artifact={artifact} />}</QueryContent></Section>
}
