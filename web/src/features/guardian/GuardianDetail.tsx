import type { UseQueryResult } from '@tanstack/react-query'
import type { GuardianPage, Policy } from './api'
import { PolicyRules } from './PolicyRules'
import { GuardianResults } from './GuardianResults'
import { QueryContent, Section } from '../../shared/layout'

type GuardianProps = {
  policy: Policy
  results: UseQueryResult<GuardianPage, Error>
  violationsOnly: boolean
  onViolationsOnly: (only: boolean) => void
}

export function GuardianDetail({ policy, results, violationsOnly, onViolationsOnly }: GuardianProps) {
  return (
    <article className="flex flex-col gap-8 px-8 py-6">
      <header className="flex flex-col gap-2">
        <h2 className="text-[22px] font-semibold tracking-tight">{policy.name} v{policy.version}</h2>
        <p className="font-mono text-[11px] text-muted">{policy.repo} · {policy.content_hash.slice(0, 12)}</p>
        <p className="whitespace-pre-wrap text-muted">{policy.description}</p>
        <p className="text-muted">Policies are applied by the worker when an attempt ends, to the start commit plus the attempt's diff. Nothing an agent wrote is run. A new version is recorded with <code className="font-mono text-[12px]">uv run aes policy add &lt;file&gt;</code>.</p>
      </header>
      <Section title="Rules"><PolicyRules rules={policy.rules} /></Section>
      <Section title="Results">
        <label className="mb-4 flex cursor-pointer items-center gap-2.5">
          <input type="checkbox" className="size-3.5 accent-(--color-accent)" checked={violationsOnly} onChange={(event) => onViolationsOnly(event.target.checked)} />
          Only attempts with violations
        </label>
        <QueryContent query={results}>{(page) => <GuardianResults page={page} />}</QueryContent>
      </Section>
    </article>
  )
}
