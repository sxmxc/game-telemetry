import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { KeyRound, Pencil, Plus, ShieldOff } from 'lucide-react'
import { toast } from 'sonner'
import { api, queries, type Key } from '@/api/client'
import { CopyButton, ErrorNotice, FormText, InlineError, Pending, Status, TableSkeleton } from './common'
import { Button } from './ui/button'
import { ConfirmDialog, FormDialog } from './ui/dialog'
import { prettyDate } from '@/lib'

type KeyAction = { type: 'generate' } | { type: 'rename' | 'revoke'; key: Key }

export function Keys({ project, csrf }: { project: string; csrf: string }) {
  const client = useQueryClient()
  const keys = useQuery(queries.keys(project))
  const [action, setAction] = useState<KeyAction | null>(null)
  const [label, setLabel] = useState('')
  const [secret, setSecret] = useState('')
  const returnFocus = useRef<HTMLButtonElement>(null)
  const generateButton = useRef<HTMLButtonElement>(null)
  function refresh() {
    void client.invalidateQueries({ queryKey: queries.projects.queryKey })
  }
  const save = useMutation({
    mutationFn: async () => {
      if (action?.type === 'generate') {
        const { secret } = await api.createKey(project, { label }, csrf)
        setSecret(secret)
      } else if (action?.type === 'rename') {
        await api.renameKey(project, action.key.id, { label }, csrf)
      }
    },
    onSuccess: () => {
      refresh()
      if (action?.type === 'rename') {
        setAction(null)
        toast.success('Key renamed')
      }
    },
  })
  const revoke = useMutation({
    mutationFn: (key: Key) => api.revokeKey(project, key.id, csrf),
    onSuccess: () => {
      refresh()
      returnFocus.current = generateButton.current
      setAction(null)
      toast.success('Key revoked')
    },
  })
  function open(next: KeyAction, trigger: HTMLButtonElement) {
    returnFocus.current = trigger
    save.reset()
    revoke.reset()
    setLabel('key' in next ? next.key.label : '')
    setAction(next)
  }
  function restoreFocus() {
    const trigger = returnFocus.current
    if (trigger?.isConnected) trigger.focus()
    else generateButton.current?.focus()
  }
  const headings = ['Label', 'Prefix', 'Status', 'Created', 'Actions']
  return <section className="detail-section" aria-labelledby="keys-title">
    <div className="section-heading"><h2 id="keys-title">Ingestion keys</h2>
      <Button ref={generateButton} variant="outline" onClick={(event) => open({ type: 'generate' }, event.currentTarget)}><Plus /> Generate key</Button>
    </div>
    {keys.isError && <ErrorNotice error={keys.error} retry={() => void keys.refetch()} />}
    {keys.isPending && <TableSkeleton headings={headings} widths={['70%', '65%', '60%', '80%', '50%']} rows={2} />}
    {keys.data && <div className="table-frame">
      <div className="table-scroll" tabIndex={0} role="region" aria-label="Ingestion keys table">
        <table><thead><tr>{headings.map((heading) => <th scope="col" key={heading}>{heading}</th>)}</tr></thead>
          <tbody>
          {keys.data.map((key) => <tr key={key.id}>
            <td className="key-label">{key.label}</td>
            <td><code>{key.prefix}…</code></td>
            <td><Status tone={key.revoked_at ? 'neutral' : 'good'}>{key.revoked_at ? 'Revoked' : 'Active'}</Status></td>
            <td><time dateTime={key.created_at}>{prettyDate(key.created_at)}</time></td>
            <td><div className="row-actions">
              <Button variant="ghost" size="icon" aria-label={'Rename ' + key.label} title="Rename key" onClick={(event) => open({ type: 'rename', key }, event.currentTarget)}><Pencil /></Button>
              {!key.revoked_at && <Button variant="ghost" size="icon" aria-label={'Revoke ' + key.label} title="Revoke key" onClick={(event) => open({ type: 'revoke', key }, event.currentTarget)}><ShieldOff /></Button>}
            </div></td>
          </tr>)}
          {!keys.data.length && <tr><td colSpan={5} className="empty-cell"><div className="empty-state small">
            <KeyRound size={20} /><h3>No ingestion keys</h3><p>Generate a key to authorize a telemetry producer.</p>
          </div></td></tr>}
          </tbody>
        </table>
      </div>
    </div>}
    <FormDialog open={!!action && action.type !== 'revoke'} onOpenChange={(open) => { if (!open && !secret) setAction(null) }}
      title={secret ? 'Ingestion key created' : action?.type === 'rename' ? 'Rename key' : 'Generate ingestion key'}
      description={secret ? 'Copy this key now. You can only view it once.' : undefined}
      locked={!!secret} busy={save.isPending} restoreFocus={restoreFocus}>
      {secret ? <div className="stack-form dialog-form">
        <div className="secret-display"><code>{secret}</code><CopyButton value={secret} label="Copy key" text="Copy key" /></div>
        <div className="dialog-actions"><Button onClick={() => { setSecret(''); setAction(null); save.reset() }}>Done</Button></div>
      </div> : <form className="stack-form dialog-form" onSubmit={(event) => { event.preventDefault(); save.mutate() }}>
        <FormText label="Key label" name="label" error={save.error} value={label} onChange={(event) => setLabel(event.target.value)} />
        <InlineError error={save.error} />
        <div className="dialog-actions">
          <Button type="button" variant="outline" disabled={save.isPending} onClick={() => setAction(null)}>Cancel</Button>
          <Button disabled={save.isPending || !label.trim()}>
            <Pending pending={save.isPending} idle={action?.type === 'rename' ? 'Save label' : 'Generate key'}>
              {action?.type === 'rename' ? 'Saving…' : 'Generating…'}
            </Pending>
          </Button>
        </div>
      </form>}
    </FormDialog>
    {action?.type === 'revoke' && <ConfirmDialog title="Revoke ingestion key"
      description={`Producers using “${action.key.label}” will lose ingestion access immediately. Historical events remain available.`}
      onClose={() => setAction(null)} onSubmit={() => revoke.mutate(action.key)} busy={revoke.isPending} error={revoke.error?.message}
      restoreFocus={restoreFocus}>
      <Pending pending={revoke.isPending} idle="Revoke key">Revoking…</Pending>
    </ConfirmDialog>}
  </section>
}
