import type { Spec, SpecControl } from './api'
import { DataTable, Section, TextList } from '../../shared/layout'
import { Button, Notice, Unavailable, Verdict } from '../../shared/ui'

type SpecFieldsProps = { spec: Spec }

function SpecFields({ spec }: SpecFieldsProps) {
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-6 gap-y-2">
      <dt className="text-muted">Category</dt>
      <dd>{spec.category ?? <Unavailable reason="category not recorded" />}</dd>
      <dt className="text-muted">Split</dt>
      <dd>{spec.split ?? <Unavailable reason="split not recorded" />}</dd>
      <dt className="text-muted">Repository</dt>
      <dd className="break-all font-mono text-[12px]">
        {spec.repo ?? <Unavailable reason="repository not recorded" />}
      </dd>
      <dt className="text-muted">Starts at</dt>
      <dd className="font-mono" title={spec.start_commit ?? undefined}>
        {spec.start_commit?.slice(0, 10) ?? <Unavailable reason="start commit not recorded" />}
      </dd>
      <dt className="text-muted">Fixed by</dt>
      <dd className="font-mono" title={spec.fix_commit ?? undefined}>
        {spec.fix_commit?.slice(0, 10) ?? <Unavailable reason="fix commit not recorded" />}
      </dd>
    </dl>
  )
}

type ControlsProps = { controls: SpecControl[] }

function Controls({ controls }: ControlsProps) {
  return (
    <Section title="Controls">
      {controls.length === 0 ? (
        <p className="text-muted">No controls declared.</p>
      ) : (
        <DataTable headings={['Id', 'Applied on', 'Expected scores']}>
          {controls.map((control) => (
            <tr key={control.id} className="border-t border-line">
              <th scope="row" className="py-2 pr-4 text-left font-mono font-normal">
                {control.id}
              </th>
              <td className="py-2 pr-4">
                {control.on === 'start' ? 'the start commit' : control.on === 'fix' ? 'the reference fix' : control.on}
              </td>
              <td className="py-2 font-mono text-[12px]">
                {Object.entries(control.expect).map(([check, value]) => (
                  <span className="block" key={check}>
                    {check} = {value}
                  </span>
                ))}
              </td>
            </tr>
          ))}
        </DataTable>
      )}
    </Section>
  )
}

type SpecStatusProps = { spec: Spec }

function SpecStatus({ spec }: SpecStatusProps) {
  return (
    <Section title="Status">
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-6 gap-y-2">
        <dt className="text-muted">Built</dt>
        <dd className="font-mono" title={spec.digest ?? undefined}>
          {spec.digest?.slice(0, 12) ?? <Unavailable reason="not built" />}
        </dd>
        <dt className="text-muted">Recorded in the task store</dt>
        <dd>{spec.task_version_id ? 'yes' : 'no'}</dd>
        <dt className="text-muted">Check</dt>
        <dd>
          <Verdict value={spec.validation.check} />
        </dd>
        <dt className="text-muted">Controls</dt>
        <dd>
          <Verdict value={spec.validation.controls} />
        </dd>
      </dl>
      <p className="mt-4 text-muted">
        Building generates the task from its spec. It proves nothing about the task until the checks have run.
        Validation needs Docker and runs on the host:
      </p>
      <pre className="mt-2 overflow-x-auto border border-line bg-panel p-3 font-mono text-[12px]">
        uv run aes tasks validate demo {spec.id}
      </pre>
    </Section>
  )
}

type SpecDetailProps = { spec: Spec; isBusy: boolean; error: string | null; onBuild: () => void }

export function SpecDetail({ spec, isBusy, error, onBuild }: SpecDetailProps) {
  if (spec.problem !== null)
    return (
      <div className="px-8 py-6">
        <Notice tone="error">{spec.problem}</Notice>
      </div>
    )
  return (
    <article className="flex flex-col gap-8 px-8 py-6">
      <header className="flex items-start justify-between gap-6">
        <h2 className="text-[22px] font-semibold tracking-tight">{spec.id}</h2>
        <Button variant="primary" disabled={isBusy} onClick={onBuild}>
          {spec.built ? 'Rebuild' : 'Build'}
        </Button>
      </header>
      {error && <Notice tone="error">{error}</Notice>}
      <SpecFields spec={spec} />
      <Section title="Hidden tests">
        <TextList items={spec.hidden_tests} empty="No hidden tests declared." />
      </Section>
      <Section title="Scope globs">
        <TextList items={spec.scope} empty="No scope globs declared." />
      </Section>
      <Controls controls={spec.controls} />
      <SpecStatus spec={spec} />
    </article>
  )
}
