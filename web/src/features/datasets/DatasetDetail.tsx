import type { DatasetDetailData, DatasetTask } from './api'
import { DataTable, Section } from '../../shared/layout'
import { Button, Notice, StateBadge, Unavailable, Verdict } from '../../shared/ui'

type TaskGroupProps = { title: string; tasks: DatasetTask[]; heldOut?: boolean }

function TaskGroup({ title, tasks, heldOut = false }: TaskGroupProps) {
  return (
    <Section title={title}>
      {heldOut && (
        <p className="mb-3 text-muted">
          Kept back to measure whether an improvement generalises. Do not tune against these.
        </p>
      )}
      {tasks.length === 0 ? (
        <p className="text-muted">No tasks in this split.</p>
      ) : (
        <DataTable headings={['Task', 'Category', 'Check', 'Controls']}>
          {tasks.map(({ task }) => (
            <tr key={task.id} className="border-t border-line">
              <th scope="row" className="py-2 pr-4 text-left font-mono text-[12px] font-normal">
                {task.task_key}
              </th>
              <td className="py-2 pr-4">{task.category ?? <Unavailable reason="category not recorded" />}</td>
              <td className="py-2 pr-4">
                <Verdict value={task.validation.check} />
              </td>
              <td className="py-2">
                <Verdict value={task.validation.controls} />
              </td>
            </tr>
          ))}
        </DataTable>
      )}
    </Section>
  )
}

type ValidationNoticesProps = { dataset: DatasetDetailData }

function ValidationNotices({ dataset }: ValidationNoticesProps) {
  return (
    <>
      {dataset.unvalidated.length > 0 && (
        <Notice>
          Not validated yet. Run on the host:{' '}
          <code className="font-mono text-[12px]">uv run aes tasks validate demo --all</code>
          {dataset.unvalidated.map((entry, index) => (
            <span className="block" key={`${index}-${entry}`}>
              {entry}
            </span>
          ))}
        </Notice>
      )}
      {dataset.problems.map((problem, index) => (
        <Notice key={`${index}-${problem}`} tone="error">
          {problem}
        </Notice>
      ))}
    </>
  )
}

type DatasetDetailProps = { dataset: DatasetDetailData; isBusy: boolean; error: string | null; onFreeze: () => void }

export function DatasetDetail({ dataset, isBusy, error, onFreeze }: DatasetDetailProps) {
  return (
    <article className="flex flex-col gap-8 px-8 py-6">
      <header className="flex items-start justify-between gap-6">
        <div>
          <div className="flex items-center gap-3">
            <h2 className="text-[22px] font-semibold tracking-tight">
              {dataset.name} v{dataset.version}
            </h2>
            <StateBadge state={dataset.state} />
          </div>
          <p className="mt-2 text-muted">
            Integrity hash{' '}
            <span className="break-all font-mono text-[12px] text-ink">
              {dataset.integrity_hash ?? <Unavailable reason="not frozen" />}
            </span>
          </p>
        </div>
        {dataset.state === 'draft' && (
          <Button variant="primary" disabled={isBusy} onClick={onFreeze}>
            Freeze
          </Button>
        )}
      </header>
      {error && <Notice tone="error">{error}</Notice>}
      <ValidationNotices dataset={dataset} />
      <TaskGroup title="Development" tasks={dataset.tasks.filter((item) => item.split === 'development')} />
      <TaskGroup title="Held-out" tasks={dataset.tasks.filter((item) => item.split === 'held-out')} heldOut />
    </article>
  )
}
