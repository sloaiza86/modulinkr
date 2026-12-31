import { useRef } from 'react'
import { Button } from '@/components/ui/button'
import { Field, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'

export function BackupFileInput({ id, label, action, file, accept, disabled, hideLabel, onChange }: {
  id: string
  label: string
  action: string
  file: File | null
  accept?: string
  disabled?: boolean
  hideLabel?: boolean
  onChange: (file: File | null) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const labelId = `${id}-label`
  const fileNameId = `${id}-name`

  return <Field>
    <FieldLabel id={labelId} htmlFor={id} className={hideLabel ? 'sr-only' : undefined}>{label}</FieldLabel>
    <Input type="file" id={id} ref={input} hidden accept={accept} disabled={disabled}
      onChange={event => onChange(event.currentTarget.files?.item(0) ?? null)} />
    <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
      <Button type="button" variant="outline" disabled={disabled}
        aria-describedby={file ? `${labelId} ${fileNameId}` : labelId} onClick={event => {
          if (!input.current) return
          event.currentTarget.focus()
          input.current.value = ''
          input.current.click()
        }}>{action}</Button>
      <span id={fileNameId} aria-live="polite" className="min-w-0 text-sm text-muted-foreground wrap-anywhere">{file?.name}</span>
    </div>
  </Field>
}
