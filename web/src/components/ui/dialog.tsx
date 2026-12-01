import type { ReactNode } from 'react'
import { AlertDialog, Dialog } from 'radix-ui'
import { X } from 'lucide-react'
import { Button } from './button'

export function FormDialog({ open, onOpenChange, title, description, busy = false, locked = false, children, restoreFocus }: {
  open: boolean
  onOpenChange: (value: boolean) => void
  title: string
  description?: string
  busy?: boolean
  locked?: boolean
  children: ReactNode
  restoreFocus?: () => void
}) {
  const preventDismiss = (event: Event) => { if (locked || busy) event.preventDefault() }
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content" {...(!description && { 'aria-describedby': undefined })}
          onOpenAutoFocus={(event) => {
            const field = event.target instanceof HTMLElement ? event.target.querySelector('input') : null
            if (field) { event.preventDefault(); field.focus() }
          }}
          onEscapeKeyDown={preventDismiss} onInteractOutside={preventDismiss}
          onCloseAutoFocus={(event) => { if (restoreFocus) { event.preventDefault(); restoreFocus() } }}>
          <Dialog.Title className="dialog-title">{title}</Dialog.Title>
          {description && <Dialog.Description className="dialog-description">{description}</Dialog.Description>}
          {!locked && <Dialog.Close asChild>
            <Button type="button" variant="ghost" size="icon" className="dialog-close" disabled={busy} aria-label="Close dialog"><X /></Button>
          </Dialog.Close>}
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

export function ConfirmDialog({ title, description, onClose, onSubmit, busy, error, restoreFocus, children }: {
  title: string
  description: string
  onClose: () => void
  onSubmit: () => void
  busy: boolean
  error?: string
  restoreFocus: () => void
  children: ReactNode
}) {
  return (
    <AlertDialog.Root open onOpenChange={(open) => { if (!open && !busy) onClose() }}>
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="dialog-overlay" />
        <AlertDialog.Content className="dialog-content"
          onEscapeKeyDown={(event) => { if (busy) event.preventDefault() }}
          onCloseAutoFocus={(event) => { event.preventDefault(); restoreFocus() }}>
          <AlertDialog.Title className="dialog-title">{title}</AlertDialog.Title>
          <AlertDialog.Description className="dialog-description">{description}</AlertDialog.Description>
          {error && <p className="field-error" role="alert">{error}</p>}
          <div className="dialog-actions">
            <AlertDialog.Cancel asChild><Button variant="outline" disabled={busy}>Cancel</Button></AlertDialog.Cancel>
            <Button variant="danger" disabled={busy} onClick={onSubmit}>{children}</Button>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  )
}
