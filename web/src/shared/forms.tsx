import { Button, Notice } from './ui'

export const FIELD = 'w-full rounded-sm border border-line bg-canvas px-2.5 py-1.5 text-ink placeholder:text-dim'
export const SLUG_HINT = 'lowercase letters, digits, . _ -'

type NameFieldProps = { value: string; onChange: (value: string) => void; required?: boolean; id: string }

export function NameField({ value, onChange, required = true, id }: NameFieldProps) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-muted">
        Name{required ? '' : ' (optional)'}
      </label>
      <input
        id={id}
        className={FIELD}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        required={required}
        pattern="[a-z0-9._\-]+"
        aria-describedby={`${id}-hint`}
      />
      <p id={`${id}-hint`} className="text-[12px] text-dim">
        {SLUG_HINT}
      </p>
    </div>
  )
}

type FormActionsProps = { error: string | null; label: string; disabled: boolean; onClose: () => void }

export function FormActions({ error, label, disabled, onClose }: FormActionsProps) {
  return (
    <>
      {error && <Notice tone="error">{error}</Notice>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={disabled}>
          {label}
        </Button>
        <Button onClick={onClose}>Cancel</Button>
      </div>
    </>
  )
}
