import { useState } from 'react'
import type { FormEvent } from 'react'
import type { DatasetCreate, Task } from './api'
import { FormActions, NameField } from '../../shared/forms'
import { Button, Unavailable } from '../../shared/ui'

type TaskChoicesProps = { tasks: Task[]; selected: string[]; onToggle: (id: string) => void; onSelectAll: () => void }

function TaskChoices({ tasks, selected, onToggle, onSelectAll }: TaskChoicesProps) {
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="mb-1.5 text-muted">Task versions</legend>
      <Button className="mb-2 self-start" onClick={onSelectAll}>
        Select all
      </Button>
      {tasks.length === 0 && <p className="text-muted">No task versions yet. Build a spec in Builder first.</p>}
      {tasks.map((task) => (
        <label key={task.id} className="flex cursor-pointer items-center gap-2.5 py-0.5">
          <input
            type="checkbox"
            className="size-3.5 accent-(--color-accent)"
            checked={selected.includes(task.id)}
            onChange={() => onToggle(task.id)}
          />
          <span>{task.task_key}</span>
          <span className="font-mono text-[11px] text-muted">
            {task.digest.slice(0, 12)} · {task.category ?? <Unavailable reason="category not recorded" />} ·{' '}
            {task.split}
          </span>
        </label>
      ))}
    </fieldset>
  )
}

type NewDatasetFormProps = {
  tasks: Task[]
  isSubmitting: boolean
  error: string | null
  onSubmit: (body: DatasetCreate) => void
  onClose: () => void
}

export function NewDatasetForm({ tasks, isSubmitting, error, onSubmit, onClose }: NewDatasetFormProps) {
  const [name, setName] = useState('')
  const [selected, setSelected] = useState<string[]>([])
  function toggle(id: string): void {
    setSelected((current) => (current.includes(id) ? current.filter((item) => item !== id) : [...current, id]))
  }
  function submit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault()
    if (!name.trim() || selected.length === 0 || isSubmitting) return
    onSubmit({ name: name.trim(), task_version_ids: selected })
  }
  return (
    <form className="flex max-w-xl flex-col gap-5 px-8 py-6" onSubmit={submit} aria-labelledby="new-dataset-heading">
      <h2 id="new-dataset-heading" className="text-[22px] font-semibold tracking-tight">
        New dataset
      </h2>
      <NameField id="dataset-name" value={name} onChange={setName} />
      <TaskChoices
        tasks={tasks}
        selected={selected}
        onToggle={toggle}
        onSelectAll={() => setSelected(tasks.map((task) => task.id))}
      />
      <FormActions
        error={error}
        label="Create draft"
        disabled={!name.trim() || selected.length === 0 || isSubmitting}
        onClose={onClose}
      />
    </form>
  )
}
