import { MAX_RUNS, plural } from './api'
import type { RunRow } from './api'
import { KindLabel } from '../../shared/agents'
import { StateBadge } from '../../shared/ui'

type RunPickerProps = { runs: RunRow[]; selected: string[]; onToggle: (runId: string) => void }

/** Every run, grouped by experiment. Nothing is hidden: whether two runs may be compared is the API's call. */
export function RunPicker({ runs, selected, onToggle }: RunPickerProps) {
  if (runs.length === 0) return <p className="px-4 py-2 text-muted">No runs yet. Create and start an experiment first.</p>
  const experiments = new Map<string, RunRow[]>()
  for (const run of runs) experiments.set(run.experiment_id, [...(experiments.get(run.experiment_id) ?? []), run])
  const isFull = selected.length >= MAX_RUNS
  return (
    <div className="flex flex-col gap-4 px-4 pb-4">
      {[...experiments.values()].map((group) => (
        <fieldset key={group[0].experiment_id} className="flex flex-col gap-0.5">
          <legend className="mb-1 w-full">
            <span className="flex items-center justify-between gap-3">
              <span className="truncate font-medium">{group[0].experiment_name}</span>
              <StateBadge state={group[0].experiment_state} />
            </span>
            <span className="block font-mono text-[11px] text-muted">
              {group[0].dataset_name} v{group[0].dataset_version} · {plural(group[0].attempts_per_task, 'attempt')} per task
            </span>
          </legend>
          {group.map((run) => {
            const isChecked = selected.includes(run.run_id)
            return (
              <label key={run.run_id} className="flex cursor-pointer items-center gap-2.5 py-0.5">
                <input
                  type="checkbox"
                  className="size-3.5 accent-(--color-accent)"
                  checked={isChecked}
                  disabled={!isChecked && isFull}
                  onChange={() => onToggle(run.run_id)}
                />
                <span className="truncate">{run.agent.name}</span>
                <KindLabel kind={run.agent.kind} />
              </label>
            )
          })}
        </fieldset>
      ))}
      {isFull && <p className="text-[12px] text-dim">One report compares at most {MAX_RUNS} runs.</p>}
    </div>
  )
}
