import { useId, type ComponentProps, type ReactNode } from 'react'
import { AlertCircle, Copy, LoaderCircle, RefreshCw } from 'lucide-react'
import { toast } from 'sonner'
import { ApiError } from '@/api/client'
import { cn, copyText } from '@/lib'
import { Button } from './ui/button'

export function PageHeading({ title, action, children }: { title: string; action?: ReactNode; children?: ReactNode }) {
  return <header className="page-heading"><div><h1>{title}</h1>{children}</div>{action}</header>
}

export function Status({ tone = 'neutral', children }: { tone?: 'neutral' | 'good' | 'bad'; children: ReactNode }) {
  return <span className={cn('status', 'status-' + tone)}><span aria-hidden="true" />{children}</span>
}

export function Pending({ pending, children, idle }: { pending: boolean; children: ReactNode; idle: ReactNode }) {
  return <span className="pending-label"><span className={pending ? 'invisible' : undefined} aria-hidden={pending}>{idle}</span>
    <span className={cn('pending-active', !pending && 'invisible')} aria-hidden={!pending}>
      <LoaderCircle className={pending ? 'spin' : undefined} />{children}
    </span></span>
}

export function ErrorNotice({ error, retry }: { error: Error; retry?: () => void }) {
  return <div className="error-notice" role="alert">
    <AlertCircle size={17} />
    <div><strong>{error instanceof ApiError && error.status === 404 ? 'Page unavailable' : 'Request failed'}</strong>
      <p>{error.message}</p></div>
    {retry && <Button variant="outline" size="small" onClick={retry}><RefreshCw /> Retry</Button>}
  </div>
}

export function InlineError({ error }: { error: Error | null }) {
  if (!error || (error instanceof ApiError && error.fields.some(({ path }) => path.length))) return null
  return <p className="field-error" role="alert">{error.message}</p>
}

export function Field({ label, error, className, ...props }: ComponentProps<'input'> & { label: string; error?: string }) {
  const id = useId()
  return <div className={cn('field', className)}>
    <label htmlFor={id}>{label}</label>
    <input id={id} className="input" aria-invalid={!!error} aria-describedby={error ? id + '-error' : undefined} {...props} />
    {error && <p className="field-error" role="alert" id={id + '-error'}>{error}</p>}
  </div>
}

export function FormText({ label, error, name = 'name', ...props }: ComponentProps<'input'> & { label: string; error: Error | null }) {
  return <Field label={label} name={name} error={error instanceof ApiError ? error.field(name) : undefined}
    required maxLength={120} {...props} />
}

export function CopyButton({ value, label, text }: { value: string; label: string; text?: string }) {
  return <Button type="button" variant="outline" size={text ? 'small' : 'icon'} aria-label={label} title={label}
    onClick={async () => {
      if (await copyText(value)) toast.success(text === 'Copy key' ? 'Key copied' : 'Copied to clipboard')
      else toast.error('Clipboard unavailable. Select and copy the text manually.')
    }}><Copy />{text}</Button>
}

export function CodeBlock({ value, label }: { value: string; label: string }) {
  return <div className="code-block"><pre tabIndex={0} aria-label={label}>{value}</pre><CopyButton value={value} label={'Copy ' + label} /></div>
}

export function Skeleton({ width = '100%' }: { width?: string }) {
  return <span className="skeleton" style={{ width }} aria-hidden="true" />
}

export function TableSkeleton({ headings, widths, rows = 4, className }: { headings: string[]; widths: string[]; rows?: number; className?: string }) {
  return <div className="table-frame" aria-busy="true" aria-label="Loading results">
    <table className={className}><thead><tr>{headings.map((heading) => <th key={heading} scope="col">{heading}</th>)}</tr></thead>
      <tbody>{Array.from({ length: rows }, (_, row) => <tr key={row}>
        {widths.map((width, index) => <td key={index}><Skeleton width={width} /></td>)}
      </tr>)}</tbody>
    </table>
  </div>
}
