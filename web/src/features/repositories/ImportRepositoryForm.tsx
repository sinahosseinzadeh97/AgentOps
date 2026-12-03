import { useState } from 'react'
import type { FormEvent } from 'react'
import type { RepositoryImport } from './api'
import { FIELD, FormActions, NameField } from '../../shared/forms'
import { Notice } from '../../shared/ui'

type ImportRepositoryFormProps = {
  isSubmitting: boolean
  error: string | null
  onSubmit: (body: RepositoryImport) => void
  onClose: () => void
}

export function ImportRepositoryForm({ isSubmitting, error, onSubmit, onClose }: ImportRepositoryFormProps) {
  const [source, setSource] = useState('')
  const [name, setName] = useState('')
  function submit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault()
    if (!source.trim() || isSubmitting) return
    onSubmit({ source: source.trim(), name: name.trim() || undefined })
  }
  return (
    <form className="flex max-w-xl flex-col gap-5 px-8 py-6" onSubmit={submit} aria-labelledby="import-heading">
      <h2 id="import-heading" className="text-[22px] font-semibold tracking-tight">
        Import repository
      </h2>
      <Notice>
        Importing copies the repository read-only. Nothing in it is executed, and the original is not changed.
      </Notice>
      <label htmlFor="repository-source" className="flex flex-col gap-1.5">
        <span className="text-muted">Local folder or https://github.com/owner/name</span>
        <input
          id="repository-source"
          className={FIELD}
          value={source}
          required
          autoFocus
          onChange={(event) => setSource(event.target.value)}
        />
      </label>
      <NameField id="repository-name" value={name} onChange={setName} required={false} />
      <FormActions error={error} label="Import" disabled={!source.trim() || isSubmitting} onClose={onClose} />
    </form>
  )
}
